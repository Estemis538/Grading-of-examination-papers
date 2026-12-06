"""Точка входа: запуск графического приложения.

    python main.py              # обычный режим: история и шаблоны сохраняются
    python main.py --session    # сеансовый режим: данные удаляются при закрытии
                                # (так работает портативная версия, см. main_portable.py)
"""

from __future__ import annotations

import logging
import sys
import traceback

import os

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from gui import theme
from gui.main_window import APP_TITLE, MainWindow
from utils.paths import enable_session_mode, is_session_mode, resource_path, user_data_dir

logger = logging.getLogger(__name__)


def load_stylesheet() -> str:
    try:
        stylesheet = resource_path("gui/style.qss").read_text(encoding="utf-8")
        # Пути к значкам подставляются при запуске: в сборке PyInstaller папка ресурсов другая.
        return stylesheet.replace("{ICONS}", resource_path("assets/icons").as_posix())
    except OSError:
        logger.warning("Файл стилей не найден, используется стандартное оформление")
        return ""


def install_exception_hook() -> None:
    """Непредвиденная ошибка показывается в окне, а не закрывает программу молча."""

    def handle_exception(exc_type, exc_value, exc_traceback) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        logger.error("Необработанное исключение:\n%s", details)
        box = QMessageBox(QMessageBox.Icon.Critical, "Непредвиденная ошибка",
                          f"В программе произошла ошибка:\n{exc_type.__name__}: {exc_value}")
        box.setDetailedText(details)
        box.exec()

    sys.excepthook = handle_exception


def run_smoke_test(app: QApplication, window: MainWindow) -> None:
    """Проверка собранной программы: окно открылось, файлы проверяются, история пишется.

    У оконного exe под Windows нет консоли, поэтому результат можно записать
    в файл (DOCX_CHECKER_SMOKE_LOG). Программа закрывается сама.
    """
    lines = [f"SMOKE TEST OK: {'session' if is_session_mode() else 'persistent'} {user_data_dir()}"]
    for path in filter(None, os.environ.get("DOCX_CHECKER_SMOKE_FILES", "").split(os.pathsep)):
        report = window.check_page._checker.check(path)
        window.history_page.add_report(report)
        lines.append(f"SMOKE CHECK {os.path.basename(path)}: errors={report.errors_count} warnings={report.warnings_count}")
    lines.append(f"SMOKE HISTORY: {window.history_store.count()}")
    log = os.environ.get("DOCX_CHECKER_SMOKE_LOG")
    if log:
        with open(log, "w", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")
    elif sys.stdout is not None:
        print("\n".join(lines), flush=True)
    QTimer.singleShot(1500, app.quit)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if "--session" in sys.argv:
        enable_session_mode()
    if is_session_mode():
        # Настройки окна тоже не должны оставаться в системе после закрытия.
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(user_data_dir() / "settings"))
    app = QApplication(sys.argv)
    # Имя приложения определяет, где QSettings хранит настройки: не меняется вместе с заголовком окна.
    app.setApplicationName("Проверка оформления DOCX")
    app.setApplicationDisplayName(APP_TITLE)
    app.setOrganizationName("DocxChecker")
    app.setWindowIcon(QIcon(str(resource_path("assets/app.ico"))))
    app.setStyle("Fusion")
    theme.load_fonts()
    app.setFont(theme.sans(13))
    app.setStyleSheet(load_stylesheet())
    install_exception_hook()

    window = MainWindow()
    screen = app.primaryScreen()
    if screen is not None:
        # Окно на большую часть экрана, но не больше разумного предела.
        available = screen.availableGeometry()
        window.resize(min(1480, int(available.width() * 0.9)), min(980, int(available.height() * 0.9)))
    window.show()
    if os.environ.get("DOCX_CHECKER_SMOKE_TEST") == "1":
        run_smoke_test(app, window)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
