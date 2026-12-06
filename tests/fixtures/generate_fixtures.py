"""Генератор тестовых DOCX-документов.

Документы создаются программно, чтобы было точно известно, какие нарушения
в них заложены. Базовый документ полностью соответствует демонстрационному
шаблону «Курсовая работа» (config/templates/01_coursework.json); остальные получаются из него
внесением конкретных нарушений.

Запуск вручную (документы появятся в tests/fixtures/documents):
    python -m tests.fixtures.generate_fixtures
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "documents"

LOREM = (
    "Оформление выпускной квалификационной работы должно соответствовать установленным требованиям, "
    "поскольку единообразие облегчает восприятие текста и проверку работы. "
    "В данном разделе рассматриваются основные положения, связанные с темой исследования."
)


@dataclass
class DocumentSpec:
    """Параметры генерируемого документа (по умолчанию — корректные)."""

    font_name: str = "Times New Roman"
    font_size_pt: float = 14
    line_spacing: float = 1.5
    alignment: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.JUSTIFY
    first_line_indent_mm: float = 12.5
    margins_mm: dict[str, float] = field(
        default_factory=lambda: {"left": 30, "right": 15, "top": 20, "bottom": 20}
    )
    page_numbers: bool = True
    include_conclusion: bool = True
    # Дополнительные изменения после построения документа.
    extra: list[Callable[[DocxDocument], None]] = field(default_factory=list)


# --- Вспомогательные функции -------------------------------------------------


def _clear_theme_fonts(style) -> None:
    """Убрать ссылки на шрифты темы, чтобы явно заданный шрифт действовал."""
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if fonts.get(qn(attr)) is not None:
            del fonts.attrib[qn(attr)]


def _set_style_font(style, name: str, size_pt: float, bold: bool | None = None) -> None:
    _clear_theme_fonts(style)
    style.font.name = name
    style.font.size = Pt(size_pt)
    style.font.color.rgb = RGBColor(0, 0, 0)
    if bold is not None:
        style.font.bold = bold
    style.font.italic = False


def add_page_number_field(paragraph) -> None:
    """Вставить поле PAGE (как делает Word: Вставка → Номер страницы)."""
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE   \\* MERGEFORMAT "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(separate)
    paragraph.add_run("2")
    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)


def configure_styles(document: DocxDocument, spec: DocumentSpec) -> None:
    normal = document.styles["Normal"]
    _set_style_font(normal, spec.font_name, spec.font_size_pt)
    fmt = normal.paragraph_format
    fmt.alignment = spec.alignment
    fmt.first_line_indent = Mm(spec.first_line_indent_mm)
    fmt.line_spacing = spec.line_spacing
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)

    heading1 = document.styles["Heading 1"]
    _set_style_font(heading1, spec.font_name, 14, bold=True)
    h1 = heading1.paragraph_format
    h1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    h1.first_line_indent = Mm(0)
    h1.page_break_before = True
    h1.space_before = Pt(0)
    h1.space_after = Pt(12)

    heading2 = document.styles["Heading 2"]
    _set_style_font(heading2, spec.font_name, 14, bold=True)
    h2 = heading2.paragraph_format
    h2.alignment = WD_ALIGN_PARAGRAPH.LEFT
    h2.first_line_indent = Mm(12.5)
    h2.space_before = Pt(12)
    h2.space_after = Pt(12)

    for list_style in ("List Bullet", "List Number"):
        fmt = document.styles[list_style].paragraph_format
        fmt.alignment = spec.alignment


def configure_section(document: DocxDocument, spec: DocumentSpec) -> None:
    section = document.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(spec.margins_mm["left"])
    section.right_margin = Mm(spec.margins_mm["right"])
    section.top_margin = Mm(spec.margins_mm["top"])
    section.bottom_margin = Mm(spec.margins_mm["bottom"])
    if spec.page_numbers:
        section.different_first_page_header_footer = True
        footer_paragraph = section.footer.paragraphs[0]
        footer_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer_paragraph.paragraph_format.first_line_indent = Mm(0)
        add_page_number_field(footer_paragraph)


def add_title_page(document: DocxDocument) -> None:
    lines = [
        "МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ",
        "Учебное заведение",
        "",
        "ДИПЛОМНАЯ РАБОТА",
        "на тему: «Пример оформления документа»",
        "",
        "Город, 2026",
    ]
    for line in lines:
        paragraph = document.add_paragraph(line)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Mm(0)


def build_document(spec: DocumentSpec) -> DocxDocument:
    document = docx.Document()
    configure_styles(document, spec)
    configure_section(document, spec)

    add_title_page(document)

    document.add_heading("СОДЕРЖАНИЕ", level=1)
    document.add_paragraph("Введение — 3. Теоретическая часть — 4. Заключение — 6.")

    document.add_heading("ВВЕДЕНИЕ", level=1)
    document.add_paragraph(LOREM)
    document.add_paragraph(LOREM)

    document.add_heading("1 ТЕОРЕТИЧЕСКАЯ ЧАСТЬ", level=1)
    document.add_heading("1.1 Обзор требований", level=2)
    document.add_paragraph(LOREM)
    document.add_paragraph("Основные требования к оформлению:")
    for item in ("единый шрифт во всём документе;", "одинаковые поля страницы;", "единый межстрочный интервал."):
        document.add_paragraph(item, style="List Bullet")

    caption = document.add_paragraph("Таблица 1 – Сравнение параметров")
    caption.alignment = WD_ALIGN_PARAGRAPH.LEFT
    caption.paragraph_format.first_line_indent = Mm(0)
    table = document.add_table(rows=3, cols=2, style="Table Grid")
    for row_index, (name, value) in enumerate([("Параметр", "Значение"), ("Шрифт", "14 pt"), ("Интервал", "1,5")]):
        table.cell(row_index, 0).text = name
        table.cell(row_index, 1).text = value
    document.add_paragraph(LOREM)

    if spec.include_conclusion:
        document.add_heading("ЗАКЛЮЧЕНИЕ", level=1)
        document.add_paragraph(LOREM)

    document.add_heading("СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ", level=1)
    for source in ("Иванов И. И. Оформление научных работ. — М., 2020. — 200 с.",
                   "Петров П. П. Методика написания дипломной работы. — СПб., 2021. — 150 с."):
        document.add_paragraph(source, style="List Number")

    for change in spec.extra:
        change(document)
    return document


# --- Варианты с нарушениями ---------------------------------------------------


def _indent_violations(document: DocxDocument) -> None:
    """Разные виды неправильных отступов первой строки."""
    body = [p for p in document.paragraphs if p.text.startswith("Оформление выпускной")]
    body[0].paragraph_format.first_line_indent = Mm(25)          # слишком большой
    body[1].paragraph_format.first_line_indent = Mm(0)           # нет отступа
    body[2].paragraph_format.first_line_indent = Mm(0)           # отступ табуляцией
    body[2].runs[0].text = "\t" + body[2].runs[0].text


def _assorted_violations(document: DocxDocument) -> None:
    """Пустые абзацы, двойные пробелы, точка в конце заголовка, разрыв нумерации."""
    paragraphs = document.paragraphs
    intro_text = next(p for p in paragraphs if p.text.startswith("Оформление выпускной"))
    intro_text.runs[0].text = intro_text.runs[0].text.replace("должно соответствовать", "должно  соответствовать")
    intro_text.add_run(" Текст с пробелом перед запятой , так делать не нужно.")
    for _ in range(3):
        intro_text.insert_paragraph_before("")
    heading = next(p for p in paragraphs if p.text == "1.1 Обзор требований")
    heading.runs[0].text = "1.1 Обзор требований."


FIXTURES: dict[str, DocumentSpec] = {
    "01_correct.docx": DocumentSpec(),
    "02_wrong_font_size.docx": DocumentSpec(font_size_pt=12),
    "03_wrong_indents.docx": DocumentSpec(extra=[_indent_violations]),
    "04_wrong_line_spacing.docx": DocumentSpec(line_spacing=1.0),
    "05_multiple_violations.docx": DocumentSpec(
        font_name="Arial",
        font_size_pt=12,
        alignment=WD_ALIGN_PARAGRAPH.LEFT,
        margins_mm={"left": 20, "right": 20, "top": 20, "bottom": 20},
        page_numbers=False,
        include_conclusion=False,
        extra=[_assorted_violations],
    ),
}


def write_invalid_files(output_dir: Path) -> dict[str, Path]:
    """Файлы, которые программа должна корректно отклонить."""
    files = {
        "broken.docx": b"PK\x03\x04" + b"\x00" * 64,                         # обрезанный ZIP
        "text_renamed.docx": "Это обычный текстовый файл.".encode("utf-8"),
        "old_word_format.docx": bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 512,
        "empty.docx": b"",
    }
    paths = {}
    for name, content in files.items():
        path = output_dir / name
        path.write_bytes(content)
        paths[name] = path
    return paths


def generate_all(output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, spec in FIXTURES.items():
        path = output_dir / name
        build_document(spec).save(path)
        paths[name] = path
    paths.update(write_invalid_files(output_dir))
    return paths


if __name__ == "__main__":
    for name, path in generate_all().items():
        print(f"{name}: {path}")
