"""存储路径布局：全部相对 data_root，不写死绝对路径。

K 线按 5 个级别分独立子库：bars/<interval>/{hot.db, archive/}。
ticks 仍在全局 hot/hot.db + archive/ticks/（不属于 K 线级别体系）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .bars import normalize_interval

# K 线只开放这 5 个级别子库。
BAR_INTERVALS: tuple[str, ...] = ("1m", "15m", "30m", "1d", "1w")


@dataclass(frozen=True, slots=True)
class StoragePaths:
    root: Path

    @property
    def catalog_db(self) -> Path:
        return self.root / "catalog.db"

    @property
    def bar_root(self) -> Path:
        return self.root / "bars"

    def bar_subdir(self, interval: str) -> Path:
        """某个级别子库根目录：bars/<interval>/。"""
        return self.bar_root / normalize_interval(interval)

    def bar_hot_db(self, interval: str) -> Path:
        """某个级别子库的热库：bars/<interval>/hot.db。"""
        return self.bar_subdir(interval) / "hot.db"

    def bar_archive_dir(self, interval: str) -> Path:
        """某个级别子库的归档根：bars/<interval>/archive/。"""
        return self.bar_subdir(interval) / "archive"

    @property
    def hot_dir(self) -> Path:
        """ticks 热库目录。"""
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

        K 线：bars/<interval>/archive/symbol=<标的>/bucket=<分区键>/part-NNN.parquet
        —— 级别由子库目录决定，路径里不再有 interval= 层。
        ticks：archive/ticks/symbol=<标的>/bucket=<分区键>/part-NNN.parquet

        分区键由周期决定：日线/周线按年(YYYY)，分钟线按月(YYYY-MM)，避免小文件爆炸。
        """
        if dataset == "bars":
            base = self.bar_archive_dir(interval)
        else:
            base = self.archive_dir / "ticks"
        return (
            base
            / f"symbol={symbol}"
            / f"bucket={bucket}"
            / f"part-{part:03d}.parquet"
        )

    def staging_partition(
        self, dataset: str, symbol: str, interval: str, bucket: str
    ) -> Path:
        return self.staging_dir / dataset / interval / symbol / bucket

    def ensure(self) -> None:
        directories = [
            self.root,
            self.bar_root,
            self.hot_dir,
            self.archive_dir,
            self.archive_dir / "ticks",
            self.staging_dir,
            self.manifest_dir,
        ]
        for interval in BAR_INTERVALS:
            directories.extend(
                [self.bar_subdir(interval), self.bar_archive_dir(interval)]
            )
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
