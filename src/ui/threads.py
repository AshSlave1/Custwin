"""Гард для QThread-воркеров: поток переживает уничтожение окна и диалога.

Qt падает с «QThread: Destroyed while thread is still running», если поток
уничтожается раньше, чем закончился run(). Поэтому такие потоки создаются
без родителя-виджета, а ссылку на них держит модульный реестр, пока поток не
завершится и не приберёт себя. Перед выходом процесса `wait_all` ждёт живые
потоки, иначе C++-объекты уничтожаются под работающим кодом.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QThread
from shiboken6 import isValid

#: Реестр живых гардов: без него Python собрал бы гард сразу после создания.
_LIVE_GUARDS: set[TaskGuard] = set()


def is_running(thread: QThread | None) -> bool:
    """Поток ещё жив и работает.

    Гард удаляет QThread после `finished`, а окно/вкладка может хранить
    ссылку дольше — прямой `isRunning()` на удалённом C++-объекте бросает
    RuntimeError, поэтому сначала проверяем живучесть обёртки.
    """
    return thread is not None and isValid(thread) and thread.isRunning()


def wait_thread(thread: QThread | None, timeout_ms: int = 3000) -> None:
    """Мягко остановить и дождаться одного потока, если он ещё работает."""
    if not is_running(thread):
        return
    assert thread is not None
    thread.quit()
    thread.wait(timeout_ms)


class TaskGuard(QObject):
    """Держит QThread и воркер живыми до `finished`.

    Гард живёт в модульном реестре, поэтому переживает уничтожение диалога
    или окна и прибирает поток только после реального завершения.
    """

    def __init__(self, thread: QThread, worker: QObject) -> None:
        super().__init__()
        self._thread = thread
        self._worker = worker
        _LIVE_GUARDS.add(self)
        thread.finished.connect(self._cleanup)

    def _cleanup(self) -> None:
        _LIVE_GUARDS.discard(self)
        for obj in (self._worker, self._thread):
            try:
                if isValid(obj):
                    obj.deleteLater()
            except RuntimeError:
                pass


def live_threads() -> list[QThread]:
    """Потоки, которые ещё держит гард и которые всё ещё выполняются."""
    return [guard._thread for guard in list(_LIVE_GUARDS) if is_running(guard._thread)]


def wait_all(timeout_ms: int = 15000) -> bool:
    """Дождаться живых потоков перед выходом процесса.

    Возвращает True, если все потоки завершились в отведённое время.
    `quit()` вызывается напрямую: если событие `done` пришло после остановки
    цикла событий, отложенный сигнал до `thread.quit` уже не доставится, и
    поток остался бы крутиться до разрушения процесса.
    """
    ok = True
    for thread in live_threads():
        thread.quit()
        if not thread.wait(timeout_ms):
            ok = False
    return ok
