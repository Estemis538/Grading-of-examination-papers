"""Пример курсовой работы для демонстрации программы.

Создаёт два документа в папке samples/:
* «Пример курсовой работы (с ошибками).docx» — реалистичная работа
  с несколькими типичными ошибками оформления;
* «Пример курсовой работы (исправленный).docx» — тот же текст без ошибок.

И те же два документа в других форматах — в папке samples/formats/:
.docm, .dotx (всегда), .pdf, .odt, .doc (если установлен LibreOffice),
а также «скан» без текстового слоя — для демонстрации сообщения об ошибке.

Запуск:  python -m samples.generate_samples
"""

from __future__ import annotations

from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Mm, Pt

from tests.fixtures.generate_fixtures import DocumentSpec, add_title_page, configure_section, configure_styles
from tests.fixtures.generate_format_fixtures import export_with_libreoffice, repack_ooxml
from tests.fixtures.generate_pdf_fixtures import write_scanned_pdf

OUTPUT_DIR = Path(__file__).resolve().parent

INTRODUCTION = [
    "Актуальность темы исследования обусловлена тем, что большинство организаций сталкивается с ростом "
    "количества обращений клиентов и сотрудников. Обработка заявок вручную, по электронной почте или "
    "в таблицах приводит к потере информации, задержкам и невозможности контролировать сроки исполнения.",
    "Целью курсовой работы является разработка информационной системы учёта заявок, позволяющей "
    "регистрировать обращения, распределять их между исполнителями и контролировать сроки выполнения.",
    "Для достижения поставленной цели необходимо решить следующие задачи:",
]
TASKS = [
    "проанализировать предметную область и существующие решения;",
    "сформулировать требования к информационной системе;",
    "спроектировать структуру базы данных;",
    "реализовать и протестировать прототип системы.",
]
INTRODUCTION_END = [
    "Объектом исследования является процесс обработки заявок в организации. Предметом исследования — "
    "методы и средства автоматизации учёта заявок.",
    "Курсовая работа состоит из введения, двух глав, заключения и списка использованных источников.",
]
CHAPTER1_1 = [
    "Заявка представляет собой зарегистрированное обращение, содержащее описание проблемы или потребности, "
    "сведения об инициаторе, дату создания и требуемый срок исполнения. Жизненный цикл заявки включает "
    "регистрацию, назначение исполнителя, выполнение работ, проверку результата и закрытие.",
    "Основными участниками процесса являются инициатор заявки, диспетчер, распределяющий обращения, "
    "и исполнитель. Для каждого участника важны своевременное получение информации о статусе заявки "
    "и прозрачность истории изменений.",
]
CHAPTER1_2 = [
    "На рынке представлено большое количество систем класса Service Desk. Крупные решения обладают "
    "широкой функциональностью, однако требуют значительных затрат на внедрение и сопровождение.",
    "Service Desk systems are widely used in IT departments to manage incidents and service requests. "
    "Они позволяют вести единый реестр обращений и формировать отчёты о работе подразделения.",
    "Для небольшой организации целесообразно использовать собственную систему, включающую только "
    "необходимые функции: регистрацию заявок, назначение исполнителя, изменение статуса и отчёты.",
]
CHAPTER2_1 = [
    "В результате анализа были выделены основные сущности предметной области: заявка, пользователь, "
    "статус и комментарий. Структура таблицы заявок приведена в таблице 1.",
]
TABLE_ROWS = [
    ("Поле", "Тип данных", "Описание"),
    ("id", "INTEGER", "Уникальный номер заявки"),
    ("title", "TEXT", "Краткое описание"),
    ("status", "TEXT", "Текущий статус"),
    ("created_at", "DATETIME", "Дата и время создания"),
]
CHAPTER2_2 = [
    "Прототип системы реализован на языке Python с использованием встроенной базы данных SQLite. "
    "Пользовательский интерфейс позволяет создавать заявки, изменять их статус и просматривать историю.",
    "Тестирование прототипа показало, что система корректно обрабатывает типовые сценарии работы "
    "и обеспечивает сохранность данных при повторном запуске.",
]
CONCLUSION = [
    "В ходе выполнения курсовой работы была проанализирована предметная область, сформулированы требования "
    "к системе, спроектирована база данных и реализован прототип информационной системы учёта заявок.",
    "Поставленные задачи решены в полном объёме, цель работы достигнута. Разработанный прототип может быть "
    "использован в качестве основы для внедрения системы в небольшой организации.",
]
SOURCES = [
    "Гагарина Л. Г. Разработка и эксплуатация автоматизированных информационных систем. — М. : ФОРУМ, 2019. — 384 с.",
    "Карпова Т. С. Базы данных: модели, разработка, реализация. — СПб. : Питер, 2020. — 304 с.",
    "Лутц М. Изучаем Python. Т. 1. — 5-е изд. — СПб. : Диалектика, 2019. — 832 с.",
]


def _toc_style(document: DocxDocument):
    """Стиль строк содержания «toc 1» (в русском Word — «Оглавление 1»)."""
    try:
        return document.styles["toc 1"]
    except KeyError:
        style = document.styles.add_style("toc 1", WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = document.styles["Normal"]
        style.paragraph_format.first_line_indent = Mm(0)
        style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        style.paragraph_format.tab_stops.add_tab_stop(Mm(165), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        return style


def _paragraphs(document: DocxDocument, texts: list[str]) -> list:
    return [document.add_paragraph(text) for text in texts]


def build_coursework(with_errors: bool) -> DocxDocument:
    spec = DocumentSpec(margins_mm={"left": 30, "right": 10 if with_errors else 15, "top": 20, "bottom": 20})
    document = docx.Document()
    configure_styles(document, spec)
    configure_section(document, spec)
    add_title_page(document)

    document.add_heading("СОДЕРЖАНИЕ", level=1)
    toc_style = _toc_style(document)
    for line, page in (("Введение", 3), ("1 Теоретические основы учёта заявок", 4),
                       ("2 Разработка информационной системы", 6), ("Заключение", 8),
                       ("Список использованных источников", 9)):
        document.add_paragraph(f"{line}\t{page}", style=toc_style)

    document.add_heading("ВВЕДЕНИЕ", level=1)
    intro = _paragraphs(document, INTRODUCTION)
    for task in TASKS:
        document.add_paragraph(task, style="List Bullet")
    _paragraphs(document, INTRODUCTION_END)

    document.add_heading("1 ТЕОРЕТИЧЕСКИЕ ОСНОВЫ УЧЁТА ЗАЯВОК", level=1)
    document.add_heading("1.1 Понятие заявки и её жизненный цикл", level=2)
    _paragraphs(document, CHAPTER1_1)
    document.add_heading("1.2 Обзор существующих решений", level=2)
    chapter1_2 = _paragraphs(document, CHAPTER1_2)

    if with_errors:
        # Абзац, вставленный из интернета с сохранением исходного форматирования.
        for run in chapter1_2[1].runs:
            run.font.name = "Calibri"
            run.font.size = Pt(12)
        chapter1_2[1].alignment = WD_ALIGN_PARAGRAPH.LEFT
        chapter1_2[1].paragraph_format.first_line_indent = Mm(0)
        # Пустые строки вместо интервала перед новой главой.
        document.add_paragraph("")
        document.add_paragraph("")
        # Двойной пробел — частая опечатка.
        intro[1].runs[0].text = intro[1].runs[0].text.replace("позволяющей регистрировать", "позволяющей  регистрировать")

    document.add_heading("2 РАЗРАБОТКА ИНФОРМАЦИОННОЙ СИСТЕМЫ", level=1)
    document.add_heading("2.1 Проектирование базы данных." if with_errors else "2.1 Проектирование базы данных",
                         level=2)
    _paragraphs(document, CHAPTER2_1)
    caption = document.add_paragraph("Таблица 1 – Структура таблицы заявок")
    caption.alignment = WD_ALIGN_PARAGRAPH.LEFT
    caption.paragraph_format.first_line_indent = Mm(0)
    table = document.add_table(rows=len(TABLE_ROWS), cols=3, style="Table Grid")
    for row_index, row in enumerate(TABLE_ROWS):
        for column_index, value in enumerate(row):
            cell = table.cell(row_index, column_index)
            cell.text = value
            cell.paragraphs[0].paragraph_format.first_line_indent = Mm(0)
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.LEFT
    document.add_heading("2.2 Реализация прототипа", level=2)
    _paragraphs(document, CHAPTER2_2)

    document.add_heading("ЗАКЛЮЧЕНИЕ", level=1)
    _paragraphs(document, CONCLUSION)

    document.add_heading("СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ", level=1)
    for source in SOURCES:
        document.add_paragraph(source, style="List Number")
    return document


def generate(output_dir: Path = OUTPUT_DIR) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        output_dir / "Пример курсовой работы (с ошибками).docx",
        output_dir / "Пример курсовой работы (исправленный).docx",
    ]
    build_coursework(with_errors=True).save(paths[0])
    build_coursework(with_errors=False).save(paths[1])
    return paths


def generate_formats(sources: list[Path], output_dir: Path = OUTPUT_DIR / "formats") -> list[Path]:
    """Примеры в других форматах для проверки поддержки .pdf, .odt, .doc, .rtf, .docm, .dotx."""
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for source in sources:
        for suffix in (".docm", ".dotx"):
            paths.append(repack_ooxml(source, output_dir / f"{source.stem}{suffix}"))
    # RTF в примеры не входит: LibreOffice при сохранении в RTF теряет оформление списков,
    # и «исправленный» пример выглядел бы содержащим ошибки.
    for target in ("pdf", "odt", "doc"):
        paths.extend(export_with_libreoffice(sources, target, output_dir).values())
    paths.append(write_scanned_pdf(output_dir / "Скан без текстового слоя.pdf"))
    return sorted(paths)


if __name__ == "__main__":
    documents = generate()
    for path in documents + generate_formats(documents):
        print(path)
