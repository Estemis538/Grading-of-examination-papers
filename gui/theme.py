"""Дизайн-система приложения: цвета, шрифты, размеры.

Направление — Swiss / Editorial: тёплый светлый фон, графитовый текст,
приглушённый бордовый акцент, тонкие разделители, нумерация разделов
01 / 02 / 03, выразительная типографика (Manrope + Source Serif 4).

Значения цветов продублированы в gui/style.qss (QSS не поддерживает
переменные); при изменении палитры правьте оба места.
"""

from __future__ import annotations

import logging

from PySide6.QtGui import QColor, QFont, QFontDatabase

from utils.paths import resource_path

logger = logging.getLogger(__name__)

# --- Палитра --------------------------------------------------------------------

BACKGROUND = "#F6F4EF"      # основной фон (тёплый светлый)
SURFACE = "#FFFFFF"         # дополнительный фон: панели, таблицы
TEXT = "#252525"            # основной текст (графит)
TEXT_MUTED = "#6E6A63"      # вторичный текст
TEXT_FAINT = "#9C978E"      # подписи, номера
ACCENT = "#873F49"          # приглушённый бордовый
ACCENT_HOVER = "#713440"
ACCENT_TINT = "#F4EAEB"     # выделение строки, фон акцентных плашек
BORDER = "#DCD9D2"          # границы и разделители
BORDER_SOFT = "#ECE9E3"     # разделители строк таблиц

ERROR = ACCENT              # ошибки — акцентным бордовым
WARNING = "#9A6B22"         # предупреждения — приглушённая охра
WARNING_TINT = "#F5EEDF"
SUCCESS = "#4F6B4C"         # соответствует — приглушённый зелёный
SUCCESS_TINT = "#EAEFE6"

STATUS_COLORS = {
    "error": ERROR,
    "warning": WARNING,
    "success": SUCCESS,
    "neutral": TEXT_FAINT,
    "progress": ACCENT,
}

# --- Шрифты ---------------------------------------------------------------------

SANS_FAMILY = "Manrope"
SERIF_FAMILY = "Source Serif 4"

_FONT_FILES = (
    "Manrope-Regular.ttf",
    "Manrope-Medium.ttf",
    "Manrope-SemiBold.ttf",
    "Manrope-Bold.ttf",
    "SourceSerif4-Regular.ttf",
    "SourceSerif4-SemiBold.ttf",
)


def load_fonts() -> bool:
    """Зарегистрировать встроенные шрифты. False — если хотя бы один не загрузился."""
    ok = True
    for file_name in _FONT_FILES:
        path = resource_path(f"assets/fonts/{file_name}")
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            logger.warning("Не удалось загрузить шрифт %s — будет использован системный", path)
            ok = False
    return ok


def sans(pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(SANS_FAMILY)
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    return font


def serif(pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont(SERIF_FAMILY)
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    return font


def color(value: str) -> QColor:
    return QColor(value)
