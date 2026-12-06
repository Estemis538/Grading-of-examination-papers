"""Пути к ресурсам приложения.

При запуске из исходников ресурсы лежат относительно корня проекта.
В сборке PyInstaller они распаковываются во временную папку sys._MEIPASS,
поэтому все обращения к ресурсам должны идти через resource_path().
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resource_path(relative_path: str | Path) -> Path:
    """Абсолютный путь к ресурсу, поставляемому вместе с программой."""
    base = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
    return base / relative_path


APP_DIR_NAME = "DocxChecker"


def builtin_templates_dir() -> Path:
    """Встроенные шаблоны требований (поставляются с программой, только чтение)."""
    return resource_path("config/templates")


def default_standard_path() -> Path:
    """Шаблон по умолчанию — «Курсовая работа» (демонстрационные значения)."""
    return builtin_templates_dir() / "01_coursework.json"


def user_data_dir() -> Path:
    """Папка данных пользователя: свои шаблоны, настройки, история проверок.

    Windows: %APPDATA%\\DocxChecker; macOS: ~/Library/Application Support/DocxChecker;
    Linux: $XDG_DATA_HOME/DocxChecker (обычно ~/.local/share/DocxChecker).
    Переменная окружения DOCX_CHECKER_DATA_DIR переопределяет путь (используется в тестах).
    """
    override = os.environ.get("DOCX_CHECKER_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_DIR_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


# --- Режимы хранения данных -----------------------------------------------------------
#
# Обычный режим (установленная программа): данные лежат в папке пользователя
# и сохраняются между запусками и после перезагрузки компьютера.
#
# Сеансовый режим (портативный exe): данные — во временной папке, которая
# удаляется при закрытии программы. История и шаблоны работают, но только
# до конца сеанса.

_SESSION_ENV = "DOCX_CHECKER_SESSION"


def enable_session_mode() -> Path:
    """Включить сеансовый режим: временная папка данных, удаляемая при выходе."""
    if is_session_mode():
        return user_data_dir()
    folder = Path(tempfile.mkdtemp(prefix="docx_checker_session_"))
    os.environ["DOCX_CHECKER_DATA_DIR"] = str(folder)
    os.environ[_SESSION_ENV] = "1"
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return folder


def is_session_mode() -> bool:
    return os.environ.get(_SESSION_ENV) == "1"


def history_db_path() -> Path:
    return user_data_dir() / "history.sqlite3"
