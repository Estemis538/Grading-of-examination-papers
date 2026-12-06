"""Тестовые документы в форматах, отличных от DOCX.

Исходные документы — DOCX из generate_fixtures.py. Из них получаются:

* .docm, .dotx, .dotm — без внешних программ (меняется тип содержимого пакета);
* .doc с содержимым DOCX (переименованный файл — частая ситуация у студентов);
* .odt, .rtf, .doc, .pdf — через LibreOffice, если он установлен;
* заведомо неверные файлы с этими расширениями.

Запуск вручную (документы появятся в tests/fixtures/documents):
    python -m tests.fixtures.generate_format_fixtures
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from core.formats import OOXML_MAIN_CONTENT_TYPES, find_libreoffice

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "documents"

# Исходные DOCX, которые размножаются в другие форматы.
SOURCES = ("01_correct.docx", "02_wrong_font_size.docx", "05_multiple_violations.docx")
LIBREOFFICE_TARGETS = ("odt", "rtf", "doc", "pdf")

_LO_FILTERS = {
    "odt": "odt",
    "rtf": "rtf",
    "doc": "doc:MS Word 97",
    "pdf": "pdf:writer_pdf_Export",
    "docx": "docx:MS Word 2007 XML",
}


def repack_ooxml(source: Path, target: Path) -> Path:
    """Сохранить DOCX как .docm/.dotx/.dotm: меняется только тип главной части пакета."""
    new_type = OOXML_MAIN_CONTENT_TYPES[target.suffix.lower()]
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(OOXML_MAIN_CONTENT_TYPES[".docx"].encode(), new_type.encode())
            dst.writestr(item, data)
    return target


def export_with_libreoffice(sources: list[Path], target: str, output_dir: Path) -> dict[Path, Path]:
    """Преобразовать файлы в формат target одной командой LibreOffice.

    Возвращает {исходный файл: результат}. Файлы с неудачным преобразованием пропускаются.
    """
    soffice = find_libreoffice()
    if soffice is None:
        return {}
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="docx_checker_lo_") as work:
        work_dir = Path(work)
        # Копии с ASCII-именами: результат легко сопоставить с исходником.
        staged = {}
        for index, source in enumerate(sources):
            copy = work_dir / f"src{index}{source.suffix}"
            shutil.copyfile(source, copy)
            staged[copy] = source
        out_dir = work_dir / "out"
        subprocess.run(
            [
                soffice,
                f"-env:UserInstallation={(work_dir / 'profile').as_uri()}",
                "--headless", "--norestore", "--nolockcheck",
                "--convert-to", _LO_FILTERS[target],
                "--outdir", str(out_dir),
                *map(str, staged),
            ],
            capture_output=True,
            timeout=300,
            check=False,
        )
        results = {}
        for copy, source in staged.items():
            produced = out_dir / f"{copy.stem}.{target}"
            if produced.is_file() and produced.stat().st_size > 0:
                final = output_dir / f"{source.stem}.{target}"
                shutil.move(produced, final)
                results[source] = final
        return results


def write_invalid_format_files(output_dir: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}

    def write(name: str, content: bytes) -> None:
        path = output_dir / name
        path.write_bytes(content)
        paths[name] = path

    write("fake.rtf", "Обычный текст с расширением .rtf".encode("utf-8"))
    write("fake.pdf", "Это не PDF".encode("utf-8"))
    write("notes.txt", "Текстовый файл".encode("utf-8"))

    # ZIP-архив без признаков OpenDocument.
    fake_odt = output_dir / "fake.odt"
    with zipfile.ZipFile(fake_odt, "w") as archive:
        archive.writestr("readme.txt", "not an odt")
    paths["fake.odt"] = fake_odt

    # Минимальный «настоящий» ODT: проходит проверку формата (нужен для теста без LibreOffice).
    minimal_odt = output_dir / "minimal.odt"
    with zipfile.ZipFile(minimal_odt, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
    paths["minimal.odt"] = minimal_odt
    return paths


def generate_format_fixtures(docx_files: dict[str, Path], output_dir: Path = DEFAULT_OUTPUT_DIR,
                             use_libreoffice: bool = True) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    correct = docx_files["01_correct.docx"]
    violations = docx_files["05_multiple_violations.docx"]

    for source in (correct, violations):
        for suffix in (".docm", ".dotx", ".dotm"):
            target = output_dir / f"{source.stem}{suffix}"
            paths[target.name] = repack_ooxml(source, target)

    renamed = output_dir / "docx_renamed.doc"
    shutil.copyfile(correct, renamed)
    paths[renamed.name] = renamed

    if use_libreoffice:
        sources = [docx_files[name] for name in SOURCES]
        for target in LIBREOFFICE_TARGETS:
            for result in export_with_libreoffice(sources, target, output_dir).values():
                paths[result.name] = result

    paths.update(write_invalid_format_files(output_dir))
    return paths


if __name__ == "__main__":
    from tests.fixtures.generate_fixtures import generate_all

    for name, path in generate_format_fixtures(generate_all()).items():
        print(f"{name}: {path}")
