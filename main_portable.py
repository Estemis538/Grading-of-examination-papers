"""Точка входа портативной версии (один exe-файл без установки).

Работает в сеансовом режиме: история проверок, свои шаблоны и настройки
хранятся во временной папке и удаляются при закрытии программы.
"""

from __future__ import annotations

import sys

from utils.paths import enable_session_mode

enable_session_mode()  # до импорта интерфейса: все пути данных должны указывать во временную папку

from main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
