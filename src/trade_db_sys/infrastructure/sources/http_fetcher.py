"""统一 HTTP 取数通道：直连优先，失败可回退到本地缓存原文。

背景：本机环境对 push2his.eastmoney.com 的 TLS 直连会被对端切断，
但同一份原始 JSON 通过其他通道取到后，程序应能正常解析与校验。
因此把"怎么拿到原文"与"怎么解析原文"解耦：

- fetch(url) 先尝试 urllib 直连；
- 直连失败时，按 url 的 sha1 前 16 位查 var/cache/sources/<hash>.txt，
  命中即用（内容是接口原始返回，逐字保存，不是加工后的数据）；
- 都没有则抛 DataSourceError。

这样在不通的环境里也能用真实原文跑通全链路，且缓存只是传输层兜底，
不改变"后台取数 -> 校验 -> 输出"的职责边界。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.request import Request, urlopen

from ...domain.errors import DataSourceError

DEFAULT_TIMEOUT = 15
USER_AGENT = "Mozilla/5.0 (compatible; trade_db_sys/0.1)"


class HttpFetcher:
    def __init__(self, cache_dir: Path | None = None, timeout: int = DEFAULT_TIMEOUT) -> None:
        self.cache_dir = cache_dir
        self.timeout = timeout

    def fetch(self, url: str, referer: str = "") -> str:
        try:
            return self._fetch_remote(url, referer)
        except Exception as remote_exc:  # noqa: BLE001 - 直连失败走缓存兜底
            cached = self._read_cache(url)
            if cached is not None:
                return cached
            raise DataSourceError(
                f"取数失败（直连 {type(remote_exc).__name__}: {remote_exc}；无本地缓存）: {url}"
            ) from remote_exc

    def save_cache(self, url: str, text: str) -> Path:
        """把已取到的真实原文按 URL 指纹落地，供直连失败时回退。"""
        if self.cache_dir is None:
            raise DataSourceError("未配置取数缓存目录")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_dir / (self._fingerprint(url) + ".txt")
        target.write_text(text, encoding="utf-8")
        return target

    # ---- 内部 ----

    def _fetch_remote(self, url: str, referer: str) -> str:
        headers = {"User-Agent": USER_AGENT}
        if referer:
            headers["Referer"] = referer
        request = Request(url, headers=headers)
        with urlopen(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8", errors="replace")

    def _read_cache(self, url: str) -> str | None:
        if self.cache_dir is None:
            return None
        target = self.cache_dir / (self._fingerprint(url) + ".txt")
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8")

    @staticmethod
    def _fingerprint(url: str) -> str:
        return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
