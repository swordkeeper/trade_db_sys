"""长期存储层：分级 K 线子库 + 全局 ticks 库 + Parquet 列式归档。

- catalog.db：标的、分区索引、水位、审计、日期→股票反查表（小数据）
- bars/<interval>/hot.db：5 个 K 线级别子库各自的热库（symbol+ts_us 主键）
- bars/<interval>/archive/：该级别归档（Parquet，symbol=/bucket= 分区）
- hot/hot.db + archive/ticks/：分时/逐笔（不属于 K 线级别体系）

成交量单位手，成交额单位万元；K 线子库内以「股票代码+日期/时间」唯一定位一根。
"""

from .engine import StorageEngine

__all__ = ["StorageEngine"]
