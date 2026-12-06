"""archive：Parquet 列式归档 + DuckDB 快速扫描。

- 写入：按 标的/周期/日期 分区，snappy 压缩，列式存储
- 读取：DuckDB 只读命中的分区文件，支持列裁剪与谓词下推
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .paths import StoragePaths
from .schema import ARROW_SCHEMAS


class ArchiveStore:
    def __init__(self, paths: StoragePaths) -> None:
        self._paths = paths

    def write_partition(
        self,
        dataset: str,
        symbol: str,
        interval: str,
        bucket: str,
        rows: Sequence[Mapping[str, Any]],
        part: int = 0,
    ) -> dict[str, Any]:
        """写一个 Parquet 分区，返回登记所需的元信息。"""
        if dataset not in ARROW_SCHEMAS:
            raise ValueError(f"未知数据集: {dataset!r}")
        target = self._paths.archive_partition(dataset, symbol, interval, bucket, part)
        target.parent.mkdir(parents=True, exist_ok=True)

        schema = ARROW_SCHEMAS[dataset]
        columns: dict[str, list[Any]] = {name: [] for name in schema.names}
        for row in rows:
            for name in schema.names:
                columns[name].append(row.get(name))
        table = pa.table(columns, schema=schema)
        pq.write_table(table, target, compression="snappy")

        timestamps = [int(row["ts_us"]) for row in rows]
        return {
            "dataset": dataset,
            "symbol": symbol,
            "interval": interval,
            "date": bucket,
            "part": part,
            "path": str(target),
            "rows": len(rows),
            "bytes": target.stat().st_size,
            "min_ts_us": min(timestamps) if timestamps else 0,
            "max_ts_us": max(timestamps) if timestamps else 0,
        }

    def read_partitions(
        self,
        dataset: str,
        files: Iterable[str | Path],
        start_ts_us: int | None = None,
        end_ts_us: int | None = None,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """用 DuckDB 扫描给定分区文件；空文件列表直接返回空。"""
        paths = [str(Path(item)) for item in files]
        if not paths:
            return []

        selected = ", ".join(columns) if columns else "*"
        list_sql = ", ".join("?" for _ in paths)
        clauses: list[str] = []
        params: list[Any] = list(paths)
        if start_ts_us is not None:
            clauses.append("ts_us >= ?")
            params.append(int(start_ts_us))
        if end_ts_us is not None:
            clauses.append("ts_us < ?")
            params.append(int(end_ts_us))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        # 关闭 Hive 分区推断：路径里的 symbol=600519 会被推断成整数，
        # 覆盖 Parquet 内部的字符串 symbol 列，导致冷热去重键类型不一致。
        # 分区元信息已在 catalog.db，不从路径猜列。
        sql = (
            f"SELECT {selected} FROM read_parquet([{list_sql}], hive_partitioning=false) "
            f"{where} ORDER BY ts_us"
        )

        with duckdb.connect(database=":memory:") as connection:
            cursor = connection.execute(sql, params)
            names = [description[0] for description in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    def remove_partition(self, path: str | Path) -> bool:
        target = Path(path)
        if target.is_file():
            target.unlink()
            return True
        return False
