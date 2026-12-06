"""Единицы измерения, используемые в DOCX, и перевод между ними.

В формате WordprocessingML встречаются:
* twip (twentieth of a point) — 1/20 пункта; поля, отступы, интервалы;
* полупункт — размер шрифта (w:sz = 28 означает 14 pt);
* EMU (English Metric Unit) — 914 400 на дюйм; так python-docx
  возвращает объекты Length.
"""

from __future__ import annotations

MM_PER_INCH = 25.4
POINTS_PER_INCH = 72
TWIPS_PER_POINT = 20
EMU_PER_INCH = 914_400
EMU_PER_MM = EMU_PER_INCH / MM_PER_INCH

# В режиме lineRule="auto" значение w:line задаётся в 240-х долях строки.
LINE_SPACING_AUTO_UNIT = 240


def twips_to_mm(twips: float) -> float:
    return twips / TWIPS_PER_POINT / POINTS_PER_INCH * MM_PER_INCH


def twips_to_pt(twips: float) -> float:
    return twips / TWIPS_PER_POINT


def half_points_to_pt(half_points: float) -> float:
    return half_points / 2


def emu_to_mm(emu: int) -> float:
    return emu / EMU_PER_MM


def mm_to_twips(mm: float) -> int:
    return round(mm / MM_PER_INCH * POINTS_PER_INCH * TWIPS_PER_POINT)


def format_number(value: float, digits: int = 1) -> str:
    """Число для вывода пользователю: без лишних нулей, с запятой."""
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def format_mm(value: float) -> str:
    return f"{format_number(value)} мм"


def format_pt(value: float) -> str:
    return f"{format_number(value)} pt"


def is_close(actual: float, expected: float, tolerance: float) -> bool:
    # Небольшой запас компенсирует погрешность округления при переводе единиц.
    return abs(actual - expected) <= tolerance + 1e-9
