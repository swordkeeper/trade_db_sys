"""轻量级定时调度器：仅依赖标准库，便于替换。"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable


class IntervalScheduler:
    def __init__(self, interval_seconds: int, logger: logging.Logger) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds 必须大于 0")
        self._interval = interval_seconds
        self._logger = logger
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, callback: Callable[[], None]) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(callback,), name="tdb-scheduler", daemon=True
        )
        self._thread.start()

    def _run(self, callback: Callable[[], None]) -> None:
        while not self._stop.is_set():
            try:
                callback()
            except Exception:  # noqa: BLE001 - 单次失败不应终止服务
                self._logger.exception("scheduled task failed")
            if self._stop.wait(self._interval):
                break

    def stop(self) -> None:
        self._stop.set()

    def wait(self) -> None:
        if self._thread:
            self._thread.join()
