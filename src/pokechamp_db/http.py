from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx


@dataclass(slots=True)
class HttpResponse:
    url: str
    status_code: int
    headers: dict[str, str]
    body: str
    fetched_at: float
    from_cache: bool = False


class CachedHttpClient:
    def __init__(self, cache_dir: Path, user_agent: str | None = None, timeout_seconds: float = 30.0) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or "pokechamp-local-db/1.0"
        self.timeout_seconds = timeout_seconds
        self._client = httpx.Client(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self.user_agent},
        )

    def _cache_key(self, url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def _cache_paths(self, url: str) -> tuple[Path, Path]:
        key = self._cache_key(url)
        return self.cache_dir / f"{key}.body", self.cache_dir / f"{key}.json"

    def _load_from_cache(self, url: str, ttl_minutes: int | None) -> HttpResponse | None:
        body_path, meta_path = self._cache_paths(url)
        if not body_path.exists() or not meta_path.exists():
            return None
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        fetched_at = float(meta.get("fetched_at", 0.0))
        if ttl_minutes is not None and ttl_minutes >= 0:
            age_seconds = time.time() - fetched_at
            if age_seconds > ttl_minutes * 60:
                return None
        return HttpResponse(
            url=url,
            status_code=int(meta["status_code"]),
            headers=dict(meta.get("headers", {})),
            body=body_path.read_text(encoding="utf-8"),
            fetched_at=fetched_at,
            from_cache=True,
        )

    def _save_cache(self, response: HttpResponse) -> None:
        body_path, meta_path = self._cache_paths(response.url)
        body_path.write_text(response.body, encoding="utf-8")
        meta_path.write_text(
            json.dumps(
                {
                    "url": response.url,
                    "status_code": response.status_code,
                    "headers": response.headers,
                    "fetched_at": response.fetched_at,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def get(self, url: str, ttl_minutes: int | None = None) -> HttpResponse:
        cached = self._load_from_cache(url, ttl_minutes)
        if cached is not None:
            return cached

        r = self._client.get(url)
        r.raise_for_status()
        body = r.text if isinstance(r.text, str) else r.content.decode(r.encoding or "utf-8", errors="replace")
        response = HttpResponse(
            url=str(r.url),
            status_code=r.status_code,
            headers={k.lower(): v for k, v in r.headers.items()},
            body=body,
            fetched_at=time.time(),
            from_cache=False,
        )
        self._save_cache(response)
        return response

    def get_json(self, url: str, ttl_minutes: int | None = None) -> dict[str, Any]:
        response = self.get(url, ttl_minutes=ttl_minutes)
        return json.loads(response.body)
