"""Вычисление фактического форматирования по цепочке наследования."""

from __future__ import annotations

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from core.style_resolver import SourceKind, StyleResolver, display_style_name


def _first_run(paragraph):
    return paragraph.runs[0]._r


def test_theme_font_is_resolved_from_document_theme():
    document = docx.Document()
    paragraph = document.add_paragraph("Текст")
    resolver = StyleResolver(document)
    font = resolver.font_name(_first_run(paragraph), resolver.paragraph_style_id(paragraph._p))
    # В шаблоне python-docx шрифт задан ссылкой на тему (minorHAnsi).
    assert font.is_known
    assert font.source is SourceKind.DOC_DEFAULTS


def test_direct_formatting_overrides_style():
    document = docx.Document()
    document.styles["Normal"].font.size = Pt(14)
    paragraph = document.add_paragraph()
    run = paragraph.add_run("Текст")
    run.font.size = Pt(12)
    resolver = StyleResolver(document)
    size = resolver.font_size_pt(run._r, resolver.paragraph_style_id(paragraph._p))
    assert size.value == 12
    assert size.source is SourceKind.DIRECT


def test_value_inherited_through_based_on_chain():
    document = docx.Document()
    document.styles["Normal"].font.size = Pt(15)
    paragraph = document.add_paragraph("Подзаголовок", style="Heading 2")
    # У «Heading 2» свой размер — удалим его, чтобы проверить наследование от Normal.
    rpr = document.styles["Heading 2"].element.rPr
    rpr.remove(rpr.find(qn("w:sz")))
    resolver = StyleResolver(document)
    size = resolver.font_size_pt(_first_run(paragraph), resolver.paragraph_style_id(paragraph._p))
    assert size.value == 15
    assert size.style_name == "Обычный"


def test_hanging_indent_is_negative():
    document = docx.Document()
    paragraph = document.add_paragraph("Текст")
    paragraph.paragraph_format.first_line_indent = Mm(-5)
    resolver = StyleResolver(document)
    assert round(resolver.first_line_indent_mm(paragraph._p).value, 1) == -5.0


def test_indent_in_characters_is_unverifiable():
    document = docx.Document()
    paragraph = document.add_paragraph("Текст")
    ind = OxmlElement("w:ind")
    ind.set(qn("w:firstLineChars"), "200")
    paragraph._p.get_or_add_pPr().append(ind)
    result = StyleResolver(document).first_line_indent_mm(paragraph._p)
    assert not result.is_known
    assert "символах" in result.uncertain_reason


def test_exact_line_spacing():
    document = docx.Document()
    paragraph = document.add_paragraph("Текст")
    paragraph.paragraph_format.line_spacing = Pt(18)
    spacing = StyleResolver(document).line_spacing(paragraph._p).value
    assert spacing.rule == "exact"
    assert spacing.value == 18


def test_cyclic_based_on_does_not_hang():
    document = docx.Document()
    style_a = document.styles.add_style("CycleA", 1)
    style_b = document.styles.add_style("CycleB", 1)
    style_a.base_style = style_b
    style_b.base_style = style_a
    paragraph = document.add_paragraph("Текст", style="CycleA")
    resolver = StyleResolver(document)
    # Не зависает и возвращает значение из параметров документа по умолчанию.
    assert resolver.font_size_pt(_first_run(paragraph), resolver.paragraph_style_id(paragraph._p)).value == 11


def test_missing_font_size_is_unverifiable():
    document = docx.Document()
    defaults = document.styles.element.find(qn("w:docDefaults"))
    size = defaults.find(f"{qn('w:rPrDefault')}/{qn('w:rPr')}/{qn('w:sz')}")
    size.getparent().remove(size)
    paragraph = document.add_paragraph("Текст")
    resolver = StyleResolver(document)
    result = resolver.font_size_pt(_first_run(paragraph), resolver.paragraph_style_id(paragraph._p))
    assert not result.is_known


def test_display_style_names():
    assert display_style_name("Normal") == "Обычный"
    assert display_style_name("heading 2") == "Заголовок 2"
    assert display_style_name("Мой стиль") == "Мой стиль"
