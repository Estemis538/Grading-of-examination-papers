"""Выполнение проверки и исправления в отдельном потоке.

Разбор большого документа занимает заметное время; если делать его
в главном потоке, окно перестанет отвечать. Поэтому проверка выполняется
в QThread, а результат и ход выполнения передаются сигналами — Qt
автоматически доставляет их в главный поток.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot

from core.checker import DocumentChecker
from core.document_loader import DocumentLoadError
from core.fixer import FixError

logger = logging.getLogger(__name__)


class CheckWorker(QObject):
    progress = Signal(int, str)       # процент, описание этапа
    finished = Signal(object)         # CheckReport
    failed = Signal(str, str)         # заголовок, текст ошибки для пользователя

    def __init__(self, task: Callable[[Callable[[int, str], None]], object], path: Path) -> None:
        super().__init__()
        self._task = task
        self._path = path

    @Slot()
    def run(self) -> None:
        try:
            report = self._task(self.progress.emit)
        except DocumentLoadError as error:
            self.failed.emit("Не удалось открыть документ", str(error))
        except FixError as error:
            self.failed.emit("Не удалось исправить документ", str(error))
        except MemoryError:
            self.failed.emit("Недостаточно памяти", "Документ слишком большой для проверки на этом компьютере.")
        except Exception as error:  # noqa: BLE001 — любая ошибка должна дойти до пользователя, а не уронить поток
            logger.exception("Непредвиденная ошибка при проверке %s", self._path)
            self.failed.emit(
                "Ошибка при проверке",
                f"Во время проверки произошла непредвиденная ошибка.\n\n{type(error).__name__}: {error}",
            )
        else:
            self.finished.emit(report)


class CheckRunner(QObject):
    """Запускает CheckWorker в отдельном потоке и следит за его жизненным циклом."""

    progress = Signal(int, str)
    finished = Signal(object)
    failed = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: QThread | None = None
        self._worker: CheckWorker | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None

    def start(self, checker: DocumentChecker, path: Path) -> None:
        self.start_task(lambda progress: checker.check(path, progress=progress), path)

    def start_task(self, task: Callable[[Callable[[int, str], None]], object], path: Path) -> None:
        """Выполнить task(progress) в фоне; результат придёт сигналом finished."""
        if self.is_running:
            return
        thread = QThread()
        worker = CheckWorker(task, path)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.progress.connect(self.progress)
        worker.finished.connect(self._on_finished)
        worker.failed.connect(self._on_failed)

        self._thread, self._worker = thread, worker
        thread.start()

    def _stop_thread(self) -> None:
        thread, worker = self._thread, self._worker
        self._thread = self._worker = None
        if thread is not None:
            thread.quit()
            thread.wait()
        if worker is not None:
            worker.deleteLater()
        if thread is not None:
            thread.deleteLater()

    def _on_finished(self, report: object) -> None:
        self._stop_thread()
        self.finished.emit(report)

    def _on_failed(self, title: str, message: str) -> None:
        self._stop_thread()
        self.failed.emit(title, message)

    def wait(self) -> None:
        """Дождаться завершения (при закрытии окна во время проверки)."""
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
