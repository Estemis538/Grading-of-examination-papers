"""Открытие документов с предварительной проверкой файла.

Прежде чем отдавать файл библиотеке, проверяем, что его содержимое
соответствует расширению: так пользователь получает понятное сообщение
(«это старый формат .doc», «файл повреждён») вместо технического исключения.

Поддерживаемые форматы и способ их обработки описаны в core/formats.py.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.opc.exceptions import PackageNotFoundError
from lxml import etree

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


# Пространства имён формата Strict Open XML (ISO/IEC 29500 Strict) и их аналоги
# в обычном (Transitional) DOCX, который понимают python-docx и большинство программ.
_STRICT_NAMESPACES = (
    ("http://purl.oclc.org/ooxml/officeDocument/relationships/extendedProperties",
     "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"),
    ("http://purl.oclc.org/ooxml/officeDocument/relationships/customProperties",
     "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"),
    ("http://purl.oclc.org/ooxml/officeDocument/extendedProperties",
     "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"),
    ("http://purl.oclc.org/ooxml/officeDocument/customProperties",
     "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"),
    ("http://purl.oclc.org/ooxml/officeDocument/relationships",
     "http://schemas.openxmlformats.org/officeDocument/2006/relationships"),
    ("http://purl.oclc.org/ooxml/officeDocument/math", "http://schemas.openxmlformats.org/officeDocument/2006/math"),
    ("http://purl.oclc.org/ooxml/officeDocument/docPropsVTypes",
     "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"),
    ("http://purl.oclc.org/ooxml/officeDocument/sharedTypes",
     "http://schemas.openxmlformats.org/officeDocument/2006/sharedTypes"),
    ("http://purl.oclc.org/ooxml/officeDocument/bibliography",
     "http://schemas.openxmlformats.org/officeDocument/2006/bibliography"),
    ("http://purl.oclc.org/ooxml/officeDocument/customXml",
     "http://schemas.openxmlformats.org/officeDocument/2006/customXml"),
    ("http://purl.oclc.org/ooxml/wordprocessingml/main", "http://schemas.openxmlformats.org/wordprocessingml/2006/main"),
    ("http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing",
     "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"),
    ("http://purl.oclc.org/ooxml/drawingml/picture", "http://schemas.openxmlformats.org/drawingml/2006/picture"),
    ("http://purl.oclc.org/ooxml/drawingml/chart", "http://schemas.openxmlformats.org/drawingml/2006/chart"),
    ("http://purl.oclc.org/ooxml/drawingml/main", "http://schemas.openxmlformats.org/drawingml/2006/main"),
    ("http://purl.oclc.org/ooxml/schemaLibrary/main", "http://schemas.openxmlformats.org/schemaLibrary/2006/main"),
)
_STRICT_MARKER = b"http://purl.oclc.org/ooxml/"
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _rels_base(rels_name: str) -> str:
    """«word/_rels/document.xml.rels» → «word»; «_rels/.rels» → «»."""
    folder = posixpath.dirname(posixpath.dirname(rels_name))
    return folder


def _resolve_target(base: str, target: str) -> str:
    target = target.split("#", 1)[0]
    path = target.lstrip("/") if target.startswith("/") else posixpath.join(base, target)
    return posixpath.normpath(path).lstrip("/")


def _drop_missing_parts(parts: dict[str, bytes]) -> list[str]:
    """Удалить ссылки на части пакета, которых нет в архиве. Возвращает имена отсутствующих частей."""
    existing = {name.lower() for name in parts}
    missing: list[str] = []
    for name in [n for n in parts if n.lower().endswith(".rels")]:
        try:
            root = etree.fromstring(parts[name])
        except etree.XMLSyntaxError:
            continue
        changed = False
        for rel in list(root):
            if rel.get("TargetMode") == "External" or not rel.get("Target"):
                continue
            target = _resolve_target(_rels_base(name), rel.get("Target"))
            if target.lower() not in existing:
                root.remove(rel)
                missing.append(target)
                changed = True
        if changed:
            parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    content_types = parts.get("[Content_Types].xml")
    if content_types is not None:
        try:
            root = etree.fromstring(content_types)
        except etree.XMLSyntaxError:
            root = None
        if root is not None:
            changed = False
            for override in root.findall(f"{{{_CT_NS}}}Override"):
                part_name = (override.get("PartName") or "").lstrip("/")
                if part_name and part_name.lower() not in existing:
                    root.remove(override)
                    changed = True
            if changed:
                parts["[Content_Types].xml"] = etree.tostring(
                    root, xml_declaration=True, encoding="UTF-8", standalone=True
                )
    return sorted(set(missing))


_STYLES_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
_OFFICE_DOCUMENT_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
_STYLES_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
# Стили, которые Word использует, если в документе нет части стилей: Times New Roman 10 pt,
# одинарный интервал, без отступов. Без этой подстановки python-docx взял бы свой шаблон (12 pt).
_WORD_BUILTIN_STYLES = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    b'<w:docDefaults><w:rPrDefault><w:rPr>'
    b'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>'
    b'<w:sz w:val="20"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr/></w:pPrDefault></w:docDefaults>'
    b'<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    b'</w:styles>'
)


def _main_part_name(parts: dict[str, bytes]) -> str | None:
    try:
        root = etree.fromstring(parts["_rels/.rels"])
    except (KeyError, etree.XMLSyntaxError):
        return None
    for rel in root:
        if rel.get("Type") == _OFFICE_DOCUMENT_REL and rel.get("Target"):
            return _resolve_target("", rel.get("Target"))
    return None


def _ensure_styles_part(parts: dict[str, bytes], infos: list[zipfile.ZipInfo]) -> bool:
    """Добавить часть стилей со встроенными значениями Word, если её нет. True — если добавлена."""
    main = _main_part_name(parts)
    if main is None or main not in parts:
        return False
    folder, file_name = posixpath.split(main)
    rels_name = posixpath.join(folder, "_rels", f"{file_name}.rels")
    if rels_name in parts:
        root = etree.fromstring(parts[rels_name])
        if any(rel.get("Type") == _STYLES_REL for rel in root):
            return False
    else:
        root = etree.Element(f"{{{_RELS_NS}}}Relationships", nsmap={None: _RELS_NS})
        infos.append(zipfile.ZipInfo(rels_name))
    used = {rel.get("Id") for rel in root}
    rel_id = next(f"rIdStyles{i}" for i in range(1, 1000) if f"rIdStyles{i}" not in used)
    etree.SubElement(root, f"{{{_RELS_NS}}}Relationship", Id=rel_id, Type=_STYLES_REL, Target="checkerStyles.xml")
    parts[rels_name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    styles_name = posixpath.join(folder, "checkerStyles.xml")
    parts[styles_name] = _WORD_BUILTIN_STYLES
    infos.append(zipfile.ZipInfo(styles_name))
    ct_root = etree.fromstring(parts["[Content_Types].xml"])
    etree.SubElement(ct_root, f"{{{_CT_NS}}}Override", PartName=f"/{styles_name}", ContentType=_STYLES_CONTENT_TYPE)
    parts["[Content_Types].xml"] = etree.tostring(ct_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return True


def _normalize_package(path: Path, main_type: str) -> tuple[io.BytesIO | None, list[str]]:
    """Привести пакет к виду, который читает python-docx, не меняя оформления.

    * .docm/.dotx/.dotm: тип главной части меняется на «документ DOCX»
      (разметка текста и стилей у них та же; макросы не выполняются);
    * Strict Open XML: пространства имён заменяются на обычные;
    * ссылки на отсутствующие части пакета удаляются (Word такие файлы открывает).

    Возвращает (пакет в памяти или None, если менять ничего не нужно; примечания для отчёта).
    """
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        parts = {info.filename: archive.read(info.filename) for info in infos if not info.is_dir()}

    notes: list[str] = []
    changed = False

    if main_type != DOCX_MAIN_CONTENT_TYPE:
        ct = parts["[Content_Types].xml"]
        parts["[Content_Types].xml"] = ct.replace(main_type.encode("utf-8"), DOCX_MAIN_CONTENT_TYPE.encode("utf-8"))
        changed = True

    if any(_STRICT_MARKER in data for name, data in parts.items() if name.lower().endswith(".rels")):
        for name, data in parts.items():
            if name.lower().endswith((".xml", ".rels")) and _STRICT_MARKER in data:
                for strict, transitional in _STRICT_NAMESPACES:
                    data = data.replace(strict.encode("ascii"), transitional.encode("ascii"))
                parts[name] = data
        notes.append(
            "Документ сохранён в формате Strict Open XML; перед проверкой он приведён к обычному формату DOCX "
            "(оформление при этом не меняется)."
        )
        changed = True

    missing = _drop_missing_parts(parts)
    if missing:
        shown = ", ".join(missing[:5]) + (" и др." if len(missing) > 5 else "")
        notes.append(
            f"В файле не хватает частей, на которые он ссылается ({shown}); проверка выполнена без них. "
            "Если документ выглядит в Word иначе, пересохраните его в Word."
        )
        changed = True

    if _ensure_styles_part(parts, infos):
        notes.append(
            "В документе нет стилей оформления (так сохраняют некоторые конвертеры и онлайн-редакторы). "
            "Проверка выполнена так, как документ показывает Word: Times New Roman 10 pt, одинарный интервал."
        )
        changed = True

    if not changed:
        return None, notes
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in infos:
            if info.filename in parts:
                target.writestr(info, parts[info.filename])
    buffer.seek(0)
    return buffer, notes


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
    package, notes = _normalize_package(path, main_type)
    document = _open_docx_package(package if package is not None else path, path.name)
    if fmt.suffix in (".docm", ".dotm") or "macroEnabled" in main_type:
        notes.append("Документ содержит макросы; при проверке они не выполняются и не учитываются.")
    if fmt.suffix in (".dotx", ".dotm") or "template" in main_type:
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
