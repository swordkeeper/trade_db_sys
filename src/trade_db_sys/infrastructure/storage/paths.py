"""存储路径布局：全部相对 data_root，不写死绝对路径。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StoragePaths:
    root: Path

    @property
    def catalog_db(self) -> Path:
        return self.root / "catalog.db"

    @property
    def hot_dir(self) -> Path:
        return self.root / "hot"

    @property
    def hot_db(self) -> Path:
        return self.hot_dir / "hot.db"

    @property
    def archive_dir(self) -> Path:
        return self.root / "archive"

    @property
    def staging_dir(self) -> Path:
        return self.root / "staging"

    @property
    def manifest_dir(self) -> Path:
        return self.root / "manifest"

    def archive_partition(
        self, dataset: str, symbol: str, interval: str, bucket: str, part: int = 0
    ) -> Path:
        """Parquet 分区文件路径。

        目录布局：archive/<dataset>/symbol=<标的>/interval=<周期>/bucket=<分区键>/part-000.parquet
        分区键由周期决定：日线/周线按年(YYYY)，分钟线按月(YYYY-MM)，避免小文件爆炸。
        Hive 风格分区名便于 DuckDB 直接按目录裁剪。
        """
        return (
            self.archive_dir
            / dataset
            / f"symbol={symbol}"
            / f"interval={interval}"
            / f"bucket={bucket}"
            / f"part-{part:03d}.parquet"
        )

    def staging_partition(
        self, dataset: str, symbol: str, interval: str, bucket: str
    ) -> Path:
        return self.staging_dir / dataset / symbol / interval / bucket

    def ensure(self) -> None:
        for directory in (
            self.root,
            self.hot_dir,
            self.archive_dir,
            self.staging_dir,
            self.manifest_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
