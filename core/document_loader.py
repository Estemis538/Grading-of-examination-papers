"""Открытие документов с предварительной проверкой файла.

Прежде чем отдавать файл библиотеке, проверяем, что его содержимое
соответствует расширению: так пользователь получает понятное сообщение
(«это старый формат .doc», «файл повреждён») вместо технического исключения.

Поддерживаемые форматы и способ их обработки описаны в core/formats.py.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError

from core.formats import (
    DOCX_MAIN_CONTENT_TYPE,
    ODT_MIMETYPE,
    OLE_SIGNATURE,
    OOXML_MAIN_CONTENT_TYPES,
    PDF_SIGNATURE,
    RTF_SIGNATURE,
    ZIP_SIGNATURE,
    ConversionError,
    DocumentFormat,
    FORMATS,
    Pipeline,
    conversion_workspace,
    convert_to_docx,
    find_libreoffice,
    format_for,
    supported_formats_text,
)


class DocumentLoadError(Exception):
    """Документ не удалось открыть. Текст сообщения предназначен пользователю."""


class UnsupportedFormatError(DocumentLoadError):
    pass


class CorruptedDocumentError(DocumentLoadError):
    pass


_HEADER_BYTES = 1024


def _read_header(path: Path) -> bytes:
    with path.open("rb") as stream:
        return stream.read(_HEADER_BYTES)


def _ooxml_main_type(path: Path) -> str:
    """Тип главной части пакета Office Open XML; проверяет целостность архива."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names:
                raise CorruptedDocumentError(f"Файл «{path.name}» повреждён: отсутствует описание содержимого.")
            content_types = archive.read("[Content_Types].xml").decode("utf-8", errors="replace")
            broken_member = archive.testzip()
            if broken_member is not None:
                raise CorruptedDocumentError(
                    f"Файл «{path.name}» повреждён: нарушена целостность части «{broken_member}»."
                )
    except zipfile.BadZipFile:
        raise CorruptedDocumentError(f"Файл «{path.name}» повреждён: архив документа не читается.") from None

    for content_type in OOXML_MAIN_CONTENT_TYPES.values():
        if content_type in content_types:
            return content_type
    raise UnsupportedFormatError(
        f"Файл «{path.name}» является архивом Office, но не документом Word "
        "(возможно, это переименованная таблица или презентация)."
    )


def _is_odt(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.read("mimetype").decode("ascii", errors="replace").strip() == ODT_MIMETYPE
    except (zipfile.BadZipFile, KeyError):
        return False


def _require_libreoffice(fmt: DocumentFormat, path: Path) -> None:
    if find_libreoffice() is None:
        raise UnsupportedFormatError(
            f"Для проверки файла «{path.name}» ({fmt.label}, {fmt.suffix}) нужна программа LibreOffice, "
            "но она не установлена. Установите LibreOffice (бесплатно) или пересохраните документ "
            "в формате .docx (Файл → Сохранить как → «Документ Word (*.docx)»)."
        )


def validate_document_file(path: str | Path) -> DocumentFormat:
    """Проверить файл, не разбирая его содержимое полностью.

    Возвращает формат, по которому файл будет обработан,
    или выбрасывает DocumentLoadError с понятным пользователю текстом.
    """
    path = Path(path)

    if not path.exists():
        raise DocumentLoadError(f"Файл не найден: {path}")
    if not path.is_file():
        raise DocumentLoadError(f"Указанный путь не является файлом: {path}")

    fmt = format_for(path)
    if fmt is None:
        suffix = path.suffix.lower() or "без расширения"
        raise UnsupportedFormatError(
            f"Формат файла «{path.name}» ({suffix}) не поддерживается. "
            f"Поддерживаются документы {supported_formats_text()}."
        )

    try:
        size = path.stat().st_size
        header = _read_header(path)
    except PermissionError:
        raise DocumentLoadError(f"Нет доступа к файлу «{path.name}». Возможно, он открыт в другой программе.") from None
    except OSError as error:
        raise DocumentLoadError(f"Не удалось прочитать файл «{path.name}»: {error.strerror}") from None

    if size == 0:
        raise CorruptedDocumentError(f"Файл «{path.name}» пустой (0 байт).")

    if fmt.pipeline in (Pipeline.DOCX, Pipeline.OOXML_VARIANT):
        if header.startswith(OLE_SIGNATURE):
            raise UnsupportedFormatError(
                f"Файл «{path.name}» имеет расширение {fmt.suffix}, но на самом деле это либо старый формат .doc, "
                "либо документ, защищённый паролем. Снимите защиту или пересохраните файл в формате .docx."
            )
        if not header.startswith(ZIP_SIGNATURE):
            raise CorruptedDocumentError(
                f"Файл «{path.name}» повреждён или не является документом Word: неверная внутренняя структура."
            )
        _ooxml_main_type(path)
        return fmt

    if fmt.pipeline is Pipeline.PDF:
        if PDF_SIGNATURE not in header:
            raise CorruptedDocumentError(f"Файл «{path.name}» повреждён или не является документом PDF.")
        return fmt

    # Форматы, которые преобразуются через LibreOffice.
    if fmt.suffix == ".doc":
        if header.startswith(ZIP_SIGNATURE):
            # Частый случай: файл .docx, переименованный в .doc. Читаем его как DOCX.
            _ooxml_main_type(path)
            return FORMATS[".docx"]
        if header.startswith(RTF_SIGNATURE):
            fmt = FORMATS[".rtf"]  # Word охотно сохраняет RTF с расширением .doc
        elif not header.startswith(OLE_SIGNATURE):
            raise CorruptedDocumentError(f"Файл «{path.name}» повреждён или не является документом Word 97–2003.")
    elif fmt.suffix == ".rtf":
        if not header.lstrip().startswith(RTF_SIGNATURE):
            raise CorruptedDocumentError(f"Файл «{path.name}» повреждён или не является документом RTF.")
    elif fmt.suffix == ".odt":
        if not header.startswith(ZIP_SIGNATURE) or not _is_odt(path):
            raise CorruptedDocumentError(f"Файл «{path.name}» повреждён или не является документом OpenDocument (.odt).")

    _require_libreoffice(fmt, path)
    return fmt


def validate_docx_file(path: str | Path) -> Path:
    """Совместимость со старым кодом: проверить файл любого поддерживаемого формата."""
    validate_document_file(path)
    return Path(path)


# --- Открытие ---------------------------------------------------------------------


@dataclass
class OpenedDocument:
    """Открытый документ, готовый к проверке.

    Для PDF docx == None: такой файл проверяется отдельным анализатором.
    notes — пояснения для отчёта (например, о преобразовании формата).
    """

    path: Path
    format: DocumentFormat
    docx: DocxDocument | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def is_pdf(self) -> bool:
        return self.format.pipeline is Pipeline.PDF


def _open_docx_package(source: Path | io.BytesIO, name: str) -> DocxDocument:
    try:
        return docx.Document(source)
    except PackageNotFoundError:
        raise CorruptedDocumentError(f"Файл «{name}» повреждён или не является документом Word.") from None
    except KeyError as error:
        raise CorruptedDocumentError(
            f"Файл «{name}» повреждён: отсутствует обязательная часть документа ({error})."
        ) from None
    except Exception as error:  # noqa: BLE001 — python-docx/lxml бросают разные исключения на битом XML
        raise CorruptedDocumentError(
            f"Не удалось разобрать содержимое файла «{name}». "
            f"Документ может быть повреждён. Техническая причина: {type(error).__name__}: {error}"
        ) from None


def _repack_as_docx(path: Path, main_type: str) -> io.BytesIO:
    """Копия пакета в памяти с типом главной части «документ DOCX».

    Шаблоны (.dotx) и документы с макросами (.docm) отличаются от .docx
    только этой строкой; разметка текста и стилей у них та же. Макросы
    при этом не выполняются и не затрагиваются.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(main_type.encode("utf-8"), DOCX_MAIN_CONTENT_TYPE.encode("utf-8"))
            target.writestr(item, data)
    buffer.seek(0)
    return buffer


def open_document(path: str | Path) -> OpenedDocument:
    """Открыть документ любого поддерживаемого формата. Ошибки — DocumentLoadError."""
    path = Path(path)
    fmt = validate_document_file(path)

    if fmt.pipeline is Pipeline.PDF:
        return OpenedDocument(path, fmt)

    if fmt.pipeline is Pipeline.CONVERT:
        with conversion_workspace() as work_dir:
            try:
                converted = convert_to_docx(path, Path(work_dir))
            except ConversionError as error:
                raise DocumentLoadError(str(error)) from None
            # python-docx читает пакет целиком в память, поэтому временную папку можно удалить.
            document = _open_docx_package(converted, path.name)
        note = (
            f"Документ в формате {fmt.suffix} ({fmt.label}) перед проверкой преобразован в DOCX "
            "с помощью LibreOffice. Отдельные параметры (особенно стили и колонтитулы) могут "
            "незначительно отличаться от того, как документ выглядит в Word."
        )
        return OpenedDocument(path, fmt, document, [note])

    main_type = _ooxml_main_type(path)
    if main_type == DOCX_MAIN_CONTENT_TYPE:
        return OpenedDocument(path, fmt, _open_docx_package(path, path.name))

    document = _open_docx_package(_repack_as_docx(path, main_type), path.name)
    notes = []
    if fmt.suffix in (".docm", ".dotm"):
        notes.append("Документ содержит макросы; при проверке они не выполняются и не учитываются.")
    if fmt.suffix in (".dotx", ".dotm"):
        notes.append("Проверяется шаблон Word: оформление оценивается так же, как у обычного документа.")
    return OpenedDocument(path, fmt, document, notes)


def load_document(path: str | Path) -> DocxDocument:
    """Открыть документ как DOCX (для всех форматов, кроме PDF)."""
    opened = open_document(path)
    if opened.docx is None:
        raise UnsupportedFormatError(
            f"Файл «{opened.path.name}» — документ PDF; он проверяется отдельным анализатором "
            "(используйте DocumentChecker.check)."
        )
    return opened.docx
