"""Генерация PDF-отчёта о проверке (ReportLab).

Оформление совпадает с интерфейсом: светлый фон, бордовый акцент, шрифты
Manrope (текст) и Source Serif 4 (крупные заголовки и числа), нумерация
разделов 01/02/03, тонкие линии.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core.models import CheckReport, Issue
from utils.paths import resource_path

ACCENT = HexColor("#873F49")
TEXT = HexColor("#252525")
MUTED = HexColor("#6E6B66")
BORDER = HexColor("#DCD9D2")
BG = HexColor("#F6F4EF")

_FONTS = {
    "Manrope": "Manrope-Regular.ttf",
    "Manrope-Medium": "Manrope-Medium.ttf",
    "Manrope-SemiBold": "Manrope-SemiBold.ttf",
    "Manrope-Bold": "Manrope-Bold.ttf",
    "SourceSerif4": "SourceSerif4-Regular.ttf",
    "SourceSerif4-SemiBold": "SourceSerif4-SemiBold.ttf",
}
_fonts_ready = False


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    for name, file in _FONTS.items():
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(resource_path(f"assets/fonts/{file}"))))
    pdfmetrics.registerFontFamily("Manrope", normal="Manrope", bold="Manrope-Bold", italic="Manrope", boldItalic="Manrope-Bold")
    _fonts_ready = True


def _styles() -> dict[str, ParagraphStyle]:
    base = dict(fontName="Manrope", fontSize=9.5, leading=13.5, textColor=TEXT, alignment=TA_LEFT)
    return {
        "title": ParagraphStyle("title", fontName="SourceSerif4-SemiBold", fontSize=26, leading=30, textColor=TEXT),
        "caps": ParagraphStyle("caps", fontName="Manrope-SemiBold", fontSize=7.5, leading=10, textColor=ACCENT),
        "section": ParagraphStyle("section", fontName="SourceSerif4-SemiBold", fontSize=15, leading=19, textColor=TEXT),
        "body": ParagraphStyle("body", **base),
        "muted": ParagraphStyle("muted", **{**base, "textColor": MUTED, "fontSize": 8.5, "leading": 12}),
        "issue": ParagraphStyle("issue", **{**base, "fontName": "Manrope-SemiBold", "fontSize": 10, "leading": 14}),
        "big": ParagraphStyle("big", fontName="SourceSerif4", fontSize=30, leading=34, textColor=TEXT),
        "bigcap": ParagraphStyle("bigcap", fontName="Manrope-SemiBold", fontSize=7, leading=10, textColor=MUTED),
    }


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def _section(number: str, title: str, s: dict[str, ParagraphStyle]) -> list:
    return [
        Spacer(1, 7 * mm),
        Paragraph(f"{number} &nbsp;—&nbsp; РАЗДЕЛ", s["caps"]),
        Spacer(1, 1.5 * mm),
        Paragraph(escape(title), s["section"]),
        Spacer(1, 1.5 * mm),
        HRFlowable(width="100%", thickness=0.6, color=BORDER, spaceAfter=3 * mm),
    ]


def _issue_block(index: int, issue: Issue, s: dict[str, ParagraphStyle]) -> KeepTogether:
    marker = " (не удалось проверить достоверно)" if issue.unverifiable else ""
    rows = [
        [_p(f"{index:02d}", s["caps"]), _p(f"{issue.rule_title}{marker}", s["issue"])],
        ["", _p(issue.message, s["body"])],
        ["", _p(f"Где: {issue.location_text}", s["muted"])],
    ]
    if issue.text_preview:
        rows.append(["", _p(f"Фрагмент: «{issue.text_preview}»", s["muted"])])
    if issue.recommendation:
        rows.append(["", _p(f"Как исправить: {issue.recommendation}", s["body"])])
    table = Table(rows, colWidths=[10 * mm, None])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ("LINEBELOW", (0, -1), (-1, -1), 0.4, BORDER),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
            ]
        )
    )
    return KeepTogether([table, Spacer(1, 3 * mm)])


def _summary(report: CheckReport, s: dict[str, ParagraphStyle]) -> Table:
    verdict = "Нарушений не найдено" if not report.issues else (
        "Найдены ошибки оформления" if report.errors_count else "Есть предупреждения"
    )
    cells = [
        [_p(str(report.errors_count), s["big"]), _p("ОШИБКИ", s["bigcap"])],
        [_p(str(report.warnings_count), s["big"]), _p("ПРЕДУПРЕЖДЕНИЯ", s["bigcap"])],
        [_p(str(report.stats.elements_checked), s["big"]), _p("ПРОВЕРЕНО ЭЛЕМЕНТОВ", s["bigcap"])],
    ]
    table = Table([[c[0] for c in cells], [c[1] for c in cells]], colWidths=[None] * 3)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BG),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("LINEAFTER", (0, 0), (-2, -1), 0.6, BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
                ("TEXTCOLOR", (0, 0), (0, 0), ACCENT),
            ]
        )
    )
    return KeepTogether([_p(verdict, s["issue"]), Spacer(1, 2 * mm), table])


def build_pdf_report(report: CheckReport, output: Path) -> Path:
    """Сохранить отчёт в PDF-файл и вернуть путь к нему."""
    _register_fonts()
    s = _styles()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    def decorate(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFillColor(BG)
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.6)
        canvas.line(20 * mm, 15 * mm, A4[0] - 20 * mm, 15 * mm)
        canvas.setFont("Manrope", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10.5 * mm, "Нормоконтроль · отчёт о проверке")
        canvas.drawRightString(A4[0] - 20 * mm, 10.5 * mm, f"Страница {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(output),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=22 * mm,
        title=f"Отчёт о проверке — {report.file_name}",
        author="ESKA",
    )

    demo = " (демонстрационные значения)" if report.standard_is_demo else ""
    story: list = [
        Paragraph("ОТЧЁТ О ПРОВЕРКЕ ОФОРМЛЕНИЯ", s["caps"]),
        Spacer(1, 2 * mm),
        _p(report.file_name, s["title"]),
        Spacer(1, 3 * mm),
        _p(f"Требования: {report.standard_name}{demo}", s["body"]),
        _p(f"Дата проверки: {report.checked_at:%d.%m.%Y %H:%M}", s["muted"]),
    ]
    story += _section("01", "Сводка", s)
    story.append(_summary(report, s))

    story += _section("02", f"Ошибки ({report.errors_count})", s)
    if report.errors:
        story += [_issue_block(i, issue, s) for i, issue in enumerate(report.errors, 1)]
    else:
        story.append(_p("Ошибок не найдено.", s["body"]))

    story += _section("03", f"Предупреждения ({report.warnings_count})", s)
    if report.warnings:
        story += [_issue_block(i, issue, s) for i, issue in enumerate(report.warnings, 1)]
    else:
        story.append(_p("Предупреждений нет.", s["body"]))

    if report.notes:
        story += _section("04", "Примечания", s)
        story += [_p(f"— {note}", s["body"]) for note in report.notes]

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output
