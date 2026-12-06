"""配置加载：读取 config/ 下的 8 个 JSON 文件，环境变量覆盖。

约定：
- 只有 config/global.json 的 project.root 允许写绝对路径；
  其余路径一律相对项目根解析。
- 配置缺文件、JSON 语法错、根路径非法时立刻报错，不静默降级。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

CONFIG_FILES = (
    "global",
    "paths",
    "app",
    "network",
    "storage",
    "logging",
    "user",
    "workbuddy",
)


class ConfigError(RuntimeError):
    """配置文件缺失、语法错误或取值非法。"""


@dataclass(slots=True)
class Settings:
    project_root: Path
    data_root: Path
    db_path: Path
    log_dir: Path
    operation_log_path: Path
    data_source: str
    symbols: list[str]
    poll_interval_seconds: int
    retention_days: int
    log_level: str = "INFO"
    console_enabled: bool = True
    console_format: str = "text"
    console_color: bool = True
    file_enabled: bool = True
    file_format: str = "json"
    file_filename: str = "app.log"
    file_max_bytes: int = 10_485_760
    file_backup_count: int = 5
    file_encoding: str = "utf-8"
    operation_log_enabled: bool = True
    operation_log_max_bytes: int = 20_971_520
    operation_log_backup_count: int = 10
    audit_enabled: bool = True
    audit_include_stacktrace: bool = False
    third_party_levels: dict[str, str] = field(default_factory=dict)

    def ensure_dirs(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.operation_log_path.parent.mkdir(parents=True, exist_ok=True)


def find_project_root(start: Path) -> Path:
    """从 start（文件或目录）向上找含 config/global.json 的目录。

    这样代码被安装成包、层级变化时也能定位项目根，不再依赖固定的 parents[N]。
    """
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / "config" / "global.json").is_file():
            return candidate
    raise ConfigError(f"从 {start} 向上未找到含 config/global.json 的项目根目录")


def _read_json_files(config_dir: Path) -> dict[str, dict[str, Any]]:
    files: dict[str, dict[str, Any]] = {}
    for name in CONFIG_FILES:
        path = config_dir / f"{name}.json"
        if not path.is_file():
            raise ConfigError(f"缺少配置文件: {path}")
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"配置文件读取失败 {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"配置文件顶层必须是对象: {path}")
        files[name] = data
    return files


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"无法解析布尔值: {value!r}")


def _flatten(files: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """把 8 个配置文件里的相关键压成 Settings 使用的扁平映射。"""
    paths = files["paths"]
    app = files["app"]
    network = files["network"]
    log_cfg = files["logging"]
    global_cfg = files["global"].get("project") or {}

    jobs = app.get("jobs") or {}
    ingest = jobs.get("ingest") or {}
    retention = app.get("retention") or {}
    console = log_cfg.get("console") or {}
    file_log = log_cfg.get("file") or {}
    op_log = log_cfg.get("operation_log") or {}
    audit = log_cfg.get("audit") or {}
    third_party = log_cfg.get("third_party") or {}

    return {
        "data_root": global_cfg.get("data_root", ""),
        "db_path": paths.get("db_file", "var/data/trade.db"),
        "log_dir": paths.get("logs", "var/logs"),
        "operation_log_path": paths.get("operation_log", "var/logs/operations.jsonl"),
        "data_source": network.get("active_source", "mock"),
        "symbols": app.get("symbols", ["BTCUSDT"]),
        "poll_interval_seconds": ingest.get("interval_seconds", 60),
        "retention_days": retention.get("days", 90),
        "log_level": log_cfg.get("level", "INFO"),
        "console_enabled": console.get("enabled", True),
        "console_format": console.get("format", "text"),
        "console_color": console.get("color", True),
        "file_enabled": file_log.get("enabled", True),
        "file_format": file_log.get("format", "json"),
        "file_filename": file_log.get("filename", "app.log"),
        "file_max_bytes": file_log.get("max_bytes", 10_485_760),
        "file_backup_count": file_log.get("backup_count", 5),
        "file_encoding": file_log.get("encoding", "utf-8"),
        "operation_log_enabled": op_log.get("enabled", True),
        "operation_log_max_bytes": op_log.get("max_bytes", 20_971_520),
        "operation_log_backup_count": op_log.get("backup_count", 10),
        "audit_enabled": audit.get("enabled", True),
        "audit_include_stacktrace": audit.get("include_stacktrace", False),
        "third_party_levels": dict(third_party),
    }


_ENV_KEYS = {
    "TDB_DATA_ROOT": "data_root",
    "TDB_DB_PATH": "db_path",
    "TDB_LOG_DIR": "log_dir",
    "TDB_DATA_SOURCE": "data_source",
    "TDB_SYMBOLS": "symbols",
    "TDB_POLL_INTERVAL_SECONDS": "poll_interval_seconds",
    "TDB_RETENTION_DAYS": "retention_days",
    "TDB_LOG_LEVEL": "log_level",
}


def _apply_env(raw: dict[str, Any]) -> None:
    for env_name, key in _ENV_KEYS.items():
        value = os.environ.get(env_name)
        if value:
            raw[key] = value


def _build_settings(raw: Mapping[str, Any], project_root: Path) -> Settings:
    """把扁平映射构造成 Settings；相对路径按项目根解析。"""
    def resolve(value: Any) -> Path:
        path = Path(str(value)).expanduser()
        return path if path.is_absolute() else project_root / path

    symbols = raw.get("symbols", ["BTCUSDT"])
    if isinstance(symbols, str):
        symbols = [item.strip() for item in symbols.split(",") if item.strip()]
    if not isinstance(symbols, (list, tuple)):
        raise ConfigError("symbols 必须是字符串或字符串数组")

    data_root_value = str(raw.get("data_root", "")).strip()
    if not data_root_value:
        raise ConfigError("缺少 project.data_root（需要长期保存的数据目录）")
    data_root = Path(data_root_value).expanduser()
    if not data_root.is_absolute():
        raise ConfigError(f"project.data_root 必须是绝对路径: {data_root_value!r}")
    data_root = data_root.resolve()

    try:
        return Settings(
            project_root=project_root,
            data_root=data_root,
            db_path=resolve(raw.get("db_path", "var/data/trade.db")),
            log_dir=resolve(raw.get("log_dir", "var/logs")),
            operation_log_path=resolve(
                raw.get("operation_log_path", "var/logs/operations.jsonl")
            ),
            data_source=str(raw.get("data_source", "mock")).strip().lower(),
            symbols=[str(item).strip().upper() for item in symbols if str(item).strip()],
            poll_interval_seconds=int(raw.get("poll_interval_seconds", 60)),
            retention_days=int(raw.get("retention_days", 90)),
            log_level=str(raw.get("log_level", "INFO")).upper(),
            console_enabled=_as_bool(raw.get("console_enabled"), True),
            console_format=str(raw.get("console_format", "text")),
            console_color=_as_bool(raw.get("console_color"), True),
            file_enabled=_as_bool(raw.get("file_enabled"), True),
            file_format=str(raw.get("file_format", "json")),
            file_filename=str(raw.get("file_filename", "app.log")),
            file_max_bytes=int(raw.get("file_max_bytes", 10_485_760)),
            file_backup_count=int(raw.get("file_backup_count", 5)),
            file_encoding=str(raw.get("file_encoding", "utf-8")),
            operation_log_enabled=_as_bool(raw.get("operation_log_enabled"), True),
            operation_log_max_bytes=int(raw.get("operation_log_max_bytes", 20_971_520)),
            operation_log_backup_count=int(raw.get("operation_log_backup_count", 10)),
            audit_enabled=_as_bool(raw.get("audit_enabled"), True),
            audit_include_stacktrace=_as_bool(raw.get("audit_include_stacktrace"), False),
            third_party_levels={
                str(k).lower(): str(v).upper()
                for k, v in (raw.get("third_party_levels") or {}).items()
            },
        )
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项取值非法: {exc}") from exc


def load_settings(base_dir: Path, config_path: Path | None = None) -> Settings:
    """读取配置；TDB_ROOT 与环境变量优先。

    config_path 可以指向配置目录，也可以指向其中任意一个 JSON（取其父目录）。
    """
    env_root = os.environ.get("TDB_ROOT", "").strip()
    if config_path is not None:
        path = Path(config_path).expanduser()
        config_dir = path if path.is_dir() else path.parent
    elif env_root:
        config_dir = Path(env_root).expanduser() / "config"
    else:
        config_dir = Path(base_dir).expanduser() / "config"
    config_dir = config_dir.resolve()

    files = _read_json_files(config_dir)

    global_cfg = files["global"].get("project") or {}
    root_value = env_root or str(global_cfg.get("root", "")).strip()
    if not root_value:
        raise ConfigError(f"{config_dir / 'global.json'} 缺少 project.root")
    project_root = Path(root_value).expanduser()
    if not project_root.is_absolute():
        raise ConfigError(f"project.root 必须是绝对路径: {root_value!r}")
    project_root = project_root.resolve()
    if not project_root.is_dir():
        raise ConfigError(f"project.root 指向的目录不存在: {project_root}")

    data_root_value = os.environ.get("TDB_DATA_ROOT", "").strip() or str(
        (global_cfg.get("data_root") or "")
    ).strip()
    if not data_root_value:
        raise ConfigError(f"{config_dir / 'global.json'} 缺少 project.data_root")
    data_root = Path(data_root_value).expanduser()
    if not data_root.is_absolute():
        raise ConfigError(f"project.data_root 必须是绝对路径: {data_root_value!r}")
    if not data_root.resolve().is_dir():
        raise ConfigError(f"project.data_root 指向的目录不存在: {data_root}")

    raw = _flatten(files)
    _apply_env(raw)
    return _build_settings(raw, project_root)
