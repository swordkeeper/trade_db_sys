"""日志配置与结构化操作日志。

- configure_logging：控制台文本日志 + 文件 JSON 日志 + 第三方库级别。
- JsonlOperationLog：实现 domain.ports.OperationLog，按大小轮转写 JSONL。
- read_operations：读取最近 N 条操作记录，供 `operations` 命令使用。
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from ..domain.ports import OperationLog
from .config import Settings

LOGGER_NAME = "trade_db_sys"


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "at": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(settings: Settings) -> logging.Logger:
    """按配置装配日志；重复调用不会叠加 handler。"""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(settings.log_level)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter: logging.Formatter
    if settings.console_format == "json":
        formatter = _JsonFormatter()
    else:
        use_color = settings.console_color and not os.environ.get("NO_COLOR")
        fmt = (
            "%(asctime)s %(levelname)-8s %(name)s %(message)s"
            if use_color
            else "%(asctime)s %(levelname)s %(name)s %(message)s"
        )
        formatter = logging.Formatter(fmt)
        if use_color:
            _patch_level_colors(formatter)

    if settings.console_enabled:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        logger.addHandler(console)

    if settings.file_enabled:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            settings.log_dir / settings.file_filename,
            maxBytes=settings.file_max_bytes,
            backupCount=settings.file_backup_count,
            encoding=settings.file_encoding,
        )
        file_handler.setFormatter(
            _JsonFormatter() if settings.file_format == "json" else logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s %(message)s"
            )
        )
        logger.addHandler(file_handler)

    for name, level in settings.third_party_levels.items():
        logging.getLogger(name).setLevel(level)

    return logger


def _patch_level_colors(formatter: logging.Formatter) -> None:
    colors = {
        "DEBUG": "\033[36m",
        "INFO": "\033[32m",
        "WARNING": "\033[33m",
        "ERROR": "\033[31m",
        "CRITICAL": "\033[35m",
    }
    reset = "\033[0m"
    original = formatter.format

    def format_with_color(record: logging.LogRecord) -> str:
        color = colors.get(record.levelname)
        if not color:
            return original(record)
        cloned = logging.makeLogRecord(record.__dict__)
        cloned.levelname = f"{color}{record.levelname}{reset}"
        return original(cloned)

    formatter.format = format_with_color  # type: ignore[method-assign]


class JsonlOperationLog(OperationLog):
    """结构化操作日志：每行一个 JSON 对象，按大小轮转。"""

    def __init__(
        self,
        path: Path,
        max_bytes: int = 20_971_520,
        backup_count: int = 10,
        enabled: bool = True,
    ) -> None:
        self._path = path
        self._max_bytes = max_bytes
        self._backup_count = backup_count
        self._enabled = enabled
        self._lock = threading.Lock()

    def record(
        self,
        action: str,
        detail: Mapping[str, Any],
        level: str = "INFO",
        at: datetime | None = None,
    ) -> None:
        if not self._enabled:
            return
        moment = at or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        entry = {
            "at": moment.astimezone(timezone.utc).isoformat(),
            "level": level,
            "action": action,
            "detail": dict(detail),
        }
        line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"

        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._max_bytes > 0 and self._path.exists():
                if self._path.stat().st_size + len(line.encode("utf-8")) > self._max_bytes:
                    self._rotate()
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line)

    def _rotate(self) -> None:
        if self._backup_count <= 0:
            self._path.write_text("", encoding="utf-8")
            return
        for index in range(self._backup_count - 1, 0, -1):
            source = self._path.with_suffix(f"{self._path.suffix}.{index}")
            target = self._path.with_suffix(f"{self._path.suffix}.{index + 1}")
            if source.exists():
                if target.exists():
                    target.unlink()
                source.rename(target)
        first = self._path.with_suffix(f"{self._path.suffix}.1")
        if first.exists():
            first.unlink()
        self._path.rename(first)


def read_operations(path: Path, limit: int) -> list[dict[str, Any]]:
    """从当前操作日志尾部读取最近 limit 条（按写入顺序返回）。"""
    if limit <= 0 or not path.is_file():
        return []
    with path.open("r", encoding="utf-8") as handle:
        lines = deque(handle, maxlen=limit)
    records: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            records.append(parsed)
    return records
