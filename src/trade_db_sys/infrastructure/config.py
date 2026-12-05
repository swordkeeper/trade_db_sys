"""配置加载：JSON 文件 + 环境变量覆盖。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


@dataclass(slots=True)
class Settings:
    db_path: Path
    log_dir: Path
    data_source: str
    symbols: list[str]
    poll_interval_seconds: int
    retention_days: int
    log_level: str = "INFO"
    operation_log_name: str = "operations.jsonl"

    @property
    def operation_log_path(self) -> Path:
        return self.log_dir / self.operation_log_name

    def ensure_dirs(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], base_dir: Path) -> "Settings":
        def resolve(value: str) -> Path:
            path = Path(value).expanduser()
            return path if path.is_absolute() else base_dir / path

        symbols = raw.get("symbols", ["BTCUSDT"])
        if isinstance(symbols, str):
            symbols = [item.strip() for item in symbols.split(",") if item.strip()]

        return cls(
            db_path=resolve(raw.get("db_path", "var/trade.db")),
            log_dir=resolve(raw.get("log_dir", "var/logs")),
            data_source=str(raw.get("data_source", "mock")),
            symbols=[str(item).strip().upper() for item in symbols if str(item).strip()],
            poll_interval_seconds=int(raw.get("poll_interval_seconds", 60)),
            retention_days=int(raw.get("retention_days", 90)),
            log_level=str(raw.get("log_level", "INFO")).upper(),
            operation_log_name=str(raw.get("operation_log_name", "operations.jsonl")),
        )


_ENV_KEYS = {
    "TDB_DB_PATH": "db_path",
    "TDB_LOG_DIR": "log_dir",
    "TDB_DATA_SOURCE": "data_source",
    "TDB_SYMBOLS": "symbols",
    "TDB_POLL_INTERVAL_SECONDS": "poll_interval_seconds",
    "TDB_RETENTION_DAYS": "retention_days",
    "TDB_LOG_LEVEL": "log_level",
}


def load_settings(base_dir: Path, config_path: Path | None = None) -> Settings:
    """读取配置；环境变量优先级高于配置文件。"""
    path = config_path or base_dir / "config" / "settings.json"
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)

    for env_name, key in _ENV_KEYS.items():
        if env_name in os.environ and os.environ[env_name] != "":
            raw[key] = os.environ[env_name]

    return Settings.from_mapping(raw, base_dir)
