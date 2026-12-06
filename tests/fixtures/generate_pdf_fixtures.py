"""Тестовые PDF-документы с точно заданной геометрией.

PDF «набираются» с помощью ReportLab вручную: известны поля, кегль,
межстрочный интервал, отступ первой строки и выравнивание. Поэтому тесты
могут проверить, что анализатор PDF восстанавливает именно эти значения.

Используется шрифт Source Serif 4 из assets/fonts (поставляется с программой),
чтобы тесты не зависели от шрифтов, установленных в системе. В тестах
требование к гарнитуре заменяется на «Source Serif 4».

Запуск вручную (документы появятся в tests/fixtures/documents):
    python -m tests.fixtures.generate_pdf_fixtures
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from utils.paths import resource_path

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "documents"

# Так анализатор называет шрифт после нормализации имени «SourceSerif4Roman-36pt».
FONT_FAMILY = "Source Serif 4 Roman"
REGULAR = "SourceSerif4-Regular"
BOLD = "SourceSerif4-SemiBold"
_FONT_FILES = {REGULAR: "assets/fonts/SourceSerif4-Regular.ttf", BOLD: "assets/fonts/SourceSerif4-SemiBold.ttf"}


def _register_fonts() -> None:
    for name, relative in _FONT_FILES.items():
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(resource_path(relative))))


def single_line_factor() -> float:
    """Высота строки при одинарном интервале — так же, как её оценивает анализатор PDF."""
    font = pymupdf.Font(fontfile=str(resource_path(_FONT_FILES[REGULAR])))
    return (font.ascender - font.descender) * 1.04


PARAGRAPH = (
    "Актуальность темы исследования обусловлена тем, что большинство организаций сталкивается с ростом "
    "количества обращений клиентов и сотрудников. Обработка заявок вручную приводит к потере информации, "
    "задержкам и невозможности контролировать сроки исполнения."
)


@dataclass
class PdfSpec:
    margins_mm: dict[str, float] = field(default_factory=lambda: {"left": 30, "right": 15, "top": 20, "bottom": 20})
    size: float = 14
    spacing: float = 1.5
    indent_mm: float = 12.5
    justify: bool = True
    page_numbers: bool = True
    heading_period: bool = False
    chapter_on_same_page: bool = False
    page_size: tuple[float, float] = A4


class _Writer:
    def __init__(self, path: Path, spec: PdfSpec, encrypt: str | None = None) -> None:
        _register_fonts()
        self.spec = spec
        self.canvas = Canvas(str(path), pagesize=spec.page_size, encrypt=encrypt)
        self.width, self.height = spec.page_size
        self.left = spec.margins_mm["left"] * mm
        self.right = self.width - spec.margins_mm["right"] * mm
        self.top = self.height - spec.margins_mm["top"] * mm
        self.bottom = spec.margins_mm["bottom"] * mm
        self.step = spec.size * single_line_factor() * spec.spacing
        self.page = 1
        self.y = self.top

    # Страницы ---------------------------------------------------------------

    def _ascent(self, size: float) -> float:
        return pdfmetrics.getAscent(REGULAR, size)

    def new_page(self) -> None:
        if self.spec.page_numbers and self.page > 1:
            self.canvas.setFont(REGULAR, 12)
            self.canvas.drawCentredString((self.left + self.right) / 2, 10 * mm, str(self.page))
        self.canvas.showPage()
        self.page += 1
        self.y = self.top

    def _next_line(self, size: float) -> float:
        """Базовая линия очередной строки; при нехватке места — новая страница."""
        if self.y == self.top:
            baseline = self.top - self._ascent(size)
        else:
            baseline = self.y - self.step
        if baseline < self.bottom:
            self.new_page()
            baseline = self.top - self._ascent(size)
        self.y = baseline
        return baseline

    # Элементы ---------------------------------------------------------------

    def centered(self, text: str, bold: bool = False, size: float | None = None) -> None:
        size = size or self.spec.size
        baseline = self._next_line(size)
        self.canvas.setFont(BOLD if bold else REGULAR, size)
        self.canvas.drawCentredString((self.left + self.right) / 2, baseline, text)
        self.y -= self.step * 0.5  # интервал после заголовка

    def heading(self, text: str, indent: bool = True) -> None:
        size = self.spec.size
        baseline = self._next_line(size)
        self.canvas.setFont(BOLD, size)
        self.canvas.drawString(self.left + (self.spec.indent_mm * mm if indent else 0), baseline, text)
        self.y -= self.step * 0.5

    def paragraph(self, text: str) -> None:
        size = self.spec.size
        words = text.split()
        space = pdfmetrics.stringWidth(" ", REGULAR, size)
        lines: list[list[str]] = []
        current: list[str] = []
        for word in words:
            start = self.left + (self.spec.indent_mm * mm if not lines else 0)
            candidate = " ".join(current + [word])
            if current and start + pdfmetrics.stringWidth(candidate, REGULAR, size) > self.right:
                lines.append(current)
                current = [word]
            else:
                current.append(word)
        if current:
            lines.append(current)

        for index, line in enumerate(lines):
            baseline = self._next_line(size)
            self.canvas.setFont(REGULAR, size)  # после перехода на новую страницу шрифт сбрасывается
            x = self.left + (self.spec.indent_mm * mm if index == 0 else 0)
            last = index == len(lines) - 1
            if self.spec.justify and not last and len(line) > 1:
                widths = [pdfmetrics.stringWidth(w, REGULAR, size) for w in line]
                gap = (self.right - x - sum(widths)) / (len(line) - 1)
                for word, width in zip(line, widths):
                    self.canvas.drawString(x, baseline, word)
                    x += width + max(gap, space)
            else:
                self.canvas.drawString(x, baseline, " ".join(line))

    def toc_line(self, title: str, page: int) -> None:
        size = self.spec.size
        baseline = self._next_line(size)
        self.canvas.setFont(REGULAR, size)
        number = str(page)
        number_width = pdfmetrics.stringWidth(number, REGULAR, size)
        dots_width = self.right - self.left - pdfmetrics.stringWidth(title + " ", REGULAR, size) - number_width
        dots = "." * int(dots_width / pdfmetrics.stringWidth(".", REGULAR, size))
        self.canvas.drawString(self.left, baseline, f"{title} {dots}")
        self.canvas.drawRightString(self.right, baseline, number)

    def save(self) -> None:
        if self.spec.page_numbers and self.page > 1:
            self.canvas.setFont(REGULAR, 12)
            self.canvas.drawCentredString((self.left + self.right) / 2, 10 * mm, str(self.page))
        self.canvas.save()


def write_coursework_pdf(path: Path, spec: PdfSpec, encrypt: str | None = None) -> Path:
    writer = _Writer(path, spec, encrypt)
    # Титульный лист
    writer.centered("МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ")
    writer.centered("КУРСОВАЯ РАБОТА", bold=True)
    writer.new_page()

    writer.centered("СОДЕРЖАНИЕ", bold=True)
    for title, page in (("Введение", 3), ("1 Теоретическая часть", 4), ("Заключение", 5),
                        ("Список использованных источников", 6)):
        writer.toc_line(title, page)
    writer.new_page()

    writer.centered("ВВЕДЕНИЕ", bold=True)
    for _ in range(3):
        writer.paragraph(PARAGRAPH)
    if not spec.chapter_on_same_page:
        writer.new_page()
    writer.centered("1 ТЕОРЕТИЧЕСКАЯ ЧАСТЬ", bold=True)
    writer.heading("1.1 Понятие заявки" + ("." if spec.heading_period else ""))
    writer.paragraph(PARAGRAPH)
    # Длинный абзац: гарантированно переносится на следующую страницу.
    writer.paragraph(" ".join([PARAGRAPH] * 4))
    writer.paragraph(PARAGRAPH)
    writer.new_page()
    writer.centered("ЗАКЛЮЧЕНИЕ", bold=True)
    writer.paragraph(PARAGRAPH)
    writer.new_page()
    writer.centered("СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ", bold=True)
    writer.paragraph("1. Гагарина Л. Г. Разработка и эксплуатация автоматизированных информационных систем. — М. : Форум, 2021. — 384 с.")
    writer.save()
    return path


def write_scanned_pdf(path: Path) -> Path:
    """«Скан»: страница-картинка без текстового слоя."""
    document = pymupdf.open()
    page = document.new_page(width=A4[0], height=A4[1])
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 70), False)
    pixmap.clear_with(200)
    page.insert_image(page.rect, pixmap=pixmap)
    document.save(path)
    return path


BASE = PdfSpec()

PDF_FIXTURES: dict[str, PdfSpec] = {
    "pdf_correct.pdf": BASE,
    "pdf_wrong_margins.pdf": replace(BASE, margins_mm={"left": 20, "right": 15, "top": 20, "bottom": 20}),
    "pdf_single_spacing.pdf": replace(BASE, spacing=1.0),
    "pdf_left_no_indent.pdf": replace(BASE, justify=False, indent_mm=0),
    "pdf_font_12.pdf": replace(BASE, size=12),
    "pdf_no_page_numbers.pdf": replace(BASE, page_numbers=False),
    "pdf_heading_issues.pdf": replace(BASE, heading_period=True, chapter_on_same_page=True),
    "pdf_letter_size.pdf": replace(BASE, page_size=(215.9 * mm, 279.4 * mm)),
}


def generate_pdf_fixtures(output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {name: write_coursework_pdf(output_dir / name, spec) for name, spec in PDF_FIXTURES.items()}
    paths["pdf_encrypted.pdf"] = write_coursework_pdf(output_dir / "pdf_encrypted.pdf", BASE, encrypt="secret")
    paths["pdf_scanned.pdf"] = write_scanned_pdf(output_dir / "pdf_scanned.pdf")
    broken = output_dir / "pdf_broken.pdf"
    broken.write_bytes(b"%PDF-1.7\n" + b"\x00garbage" * 64)
    paths["pdf_broken.pdf"] = broken
    return paths


if __name__ == "__main__":
    for name, path in generate_pdf_fixtures().items():
        print(f"{name}: {path}")
