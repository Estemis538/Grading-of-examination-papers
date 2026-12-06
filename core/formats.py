"""Поддерживаемые форматы документов и их подготовка к проверке.

Проверка оформления опирается на модель DOCX (стили, абзацы, секции).
Остальные форматы приводятся к ней или проверяются отдельно:

* .docx                — проверяется напрямую;
* .docm, .dotx, .dotm  — тот же формат Office Open XML (с макросами или
                         шаблон): программа читает их без преобразования,
                         макросы не выполняются;
* .doc, .rtf, .odt     — преобразуются в DOCX через LibreOffice
                         (если он установлен), затем проверяются как DOCX;
* .pdf                 — проверяется отдельным анализатором по положению
                         текста на страницах (core/pdf_model.py).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Pipeline(Enum):
    DOCX = "docx"            # открывается python-docx напрямую
    OOXML_VARIANT = "ooxml"  # .docm/.dotx/.dotm — меняется только тип содержимого
    CONVERT = "convert"      # преобразование через LibreOffice
    PDF = "pdf"              # отдельный анализатор PDF


@dataclass(frozen=True)
class DocumentFormat:
    suffix: str
    label: str
    pipeline: Pipeline


FORMATS: dict[str, DocumentFormat] = {
    fmt.suffix: fmt
    for fmt in (
        DocumentFormat(".docx", "Документ Word", Pipeline.DOCX),
        DocumentFormat(".docm", "Документ Word с макросами", Pipeline.OOXML_VARIANT),
        DocumentFormat(".dotx", "Шаблон Word", Pipeline.OOXML_VARIANT),
        DocumentFormat(".dotm", "Шаблон Word с макросами", Pipeline.OOXML_VARIANT),
        DocumentFormat(".doc", "Документ Word 97–2003", Pipeline.CONVERT),
        DocumentFormat(".rtf", "Документ RTF", Pipeline.CONVERT),
        DocumentFormat(".odt", "Документ OpenDocument", Pipeline.CONVERT),
        DocumentFormat(".pdf", "Документ PDF", Pipeline.PDF),
    )
}

SUPPORTED_SUFFIXES: tuple[str, ...] = tuple(FORMATS)

# Фильтр для диалога выбора файла.
FILE_DIALOG_FILTER = (
    "Все поддерживаемые документы (" + " ".join(f"*{s}" for s in SUPPORTED_SUFFIXES) + ");;"
    "Документы Word (*.docx *.docm *.dotx *.dotm *.doc);;"
    "Документы PDF (*.pdf);;"
    "OpenDocument и RTF (*.odt *.rtf);;"
    "Все файлы (*)"
)

# Типы содержимого главной части пакета Office Open XML.
DOCX_MAIN_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
OOXML_MAIN_CONTENT_TYPES: dict[str, str] = {
    ".docx": DOCX_MAIN_CONTENT_TYPE,
    ".docm": "application/vnd.ms-word.document.macroEnabled.main+xml",
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
    ".dotm": "application/vnd.ms-word.template.macroEnabledTemplate.main+xml",
}

OLE_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
ZIP_SIGNATURE = b"PK\x03\x04"
PDF_SIGNATURE = b"%PDF-"
RTF_SIGNATURE = b"{\\rtf"
ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"

CONVERSION_TIMEOUT_S = 180


def format_for(path: Path) -> DocumentFormat | None:
    return FORMATS.get(path.suffix.lower())


def supported_formats_text() -> str:
    """«.docx, .docm, … и .pdf» — для сообщений пользователю."""
    suffixes = list(SUPPORTED_SUFFIXES)
    return ", ".join(suffixes[:-1]) + " и " + suffixes[-1]


# --- LibreOffice -----------------------------------------------------------------


class ConversionError(Exception):
    """Преобразование не удалось. Текст сообщения предназначен пользователю."""


def find_libreoffice() -> str | None:
    """Путь к исполняемому файлу LibreOffice или None.

    Переменная окружения DOCX_CHECKER_SOFFICE позволяет указать путь явно
    (или отключить преобразование, если задать пустую строку).
    """
    override = os.environ.get("DOCX_CHECKER_SOFFICE")
    if override is not None:
        return override or None
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    candidates: list[Path] = []
    if sys.platform == "win32":
        for env in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(env)
            if root:
                candidates.append(Path(root) / "LibreOffice" / "program" / "soffice.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def convert_to_docx(source: Path, work_dir: Path, profile_dir: Path | None = None) -> Path:
    """Преобразовать документ в DOCX с помощью LibreOffice (без окна).

    Файл предварительно копируется в work_dir под простым именем: так
    LibreOffice не создаёт файлы блокировки рядом с документом пользователя
    и не спотыкается о необычные символы в пути.
    """
    soffice = find_libreoffice()
    if soffice is None:
        raise ConversionError(
            f"Для проверки файлов {source.suffix.lower()} нужна программа LibreOffice (бесплатная), "
            "но она не найдена. Установите LibreOffice или пересохраните документ в формате .docx "
            "(Файл → Сохранить как → «Документ Word (*.docx)»)."
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    staged = work_dir / f"source{source.suffix.lower()}"
    shutil.copyfile(source, staged)
    out_dir = work_dir / "out"
    out_dir.mkdir(exist_ok=True)
    # Отдельный профиль: преобразование работает, даже если LibreOffice уже открыт у пользователя.
    profile = profile_dir or (work_dir / "profile")

    command = [
        soffice,
        f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--convert-to",
        "docx:MS Word 2007 XML",
        "--outdir",
        str(out_dir),
        str(staged),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=CONVERSION_TIMEOUT_S,
            check=False,
            # Без окна консоли на Windows.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise ConversionError(
            f"LibreOffice не успел преобразовать «{source.name}» за {CONVERSION_TIMEOUT_S} с. "
            "Пересохраните документ в формате .docx вручную."
        ) from None
    except OSError as error:
        raise ConversionError(f"Не удалось запустить LibreOffice: {error}") from None

    converted = out_dir / "source.docx"
    if not converted.is_file() or converted.stat().st_size == 0:
        details = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()
        raise ConversionError(
            f"LibreOffice не смог преобразовать «{source.name}» в DOCX. "
            "Файл может быть повреждён или защищён паролем."
            + (f" Сообщение LibreOffice: {details[:300]}" if details else "")
        )
    return converted


def conversion_workspace() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="docx_checker_convert_")
