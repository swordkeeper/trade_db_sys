"""长期存储层：SQLite 目录/热库 + Parquet 列式归档。

- catalog.db：标的、分区索引、水位、审计（小数据）
- hot/hot.db：近期高频写入，WAL 模式，幂等
- archive/：按 标的/周期/日期 分区的 Parquet 文件（大批量冷数据）
"""

from .engine import StorageEngine

__all__ = ["StorageEngine"]
