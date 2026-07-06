from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from config import OPENALEX_MAILTO


OPENALEX_BASE_URL = "https://api.openalex.org"
ORCID_BASE_URL = "https://pub.orcid.org/v3.0"
USER_AGENT = "ai-top250-dashboard/1.0"
HTTP_SESSION = requests.Session()
HTTP_SESSION.headers.update({"User-Agent": USER_AGENT})


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def sanitize_id(value: str) -> str:
    return value.replace("https://", "").replace("/", "_").replace(":", "_").replace("?", "_")


class JsonCache:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def path(self, *parts: str) -> Path:
        return self.base_dir.joinpath(*parts)

    def load(self, path: Path) -> Any | None:
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def save(self, path: Path, data: Any) -> None:
        ensure_parent(path)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)


def request_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    max_attempts: int = 6,
    timeout: int = 60,
) -> Any:
    request_headers = {}
    if headers:
        request_headers.update(headers)

    for attempt in range(max_attempts):
        response = HTTP_SESSION.get(url, params=params, headers=request_headers, timeout=timeout)
        if response.status_code == 200:
            return response.json()

        if response.status_code in {429, 500, 502, 503, 504} and attempt < max_attempts - 1:
            retry_after = response.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = int(retry_after)
            else:
                delay = min(2 ** attempt, 60)
            time.sleep(delay)
            continue

        response.raise_for_status()

    raise RuntimeError(f"Failed to fetch {url} after {max_attempts} attempts")


class OpenAlexClient:
    def __init__(self, cache_dir: Path) -> None:
        self.cache = JsonCache(cache_dir)

    def fetch_candidate_page(
        self,
        *,
        page: int,
        per_page: int,
        topic_ids: list[str],
        refresh: bool = False,
    ) -> Any:
        topic_filter = "|".join(topic_ids)
        params = {
            "filter": f"topics.id:{topic_filter},last_known_institutions.country_code:!IN",
            "sort": "cited_by_count:desc",
            "per-page": per_page,
            "page": page,
        }
        if OPENALEX_MAILTO:
            params["mailto"] = OPENALEX_MAILTO

        cache_name = f"candidates_page_{page}.json"
        cache_path = self.cache.path("candidate_pages", cache_name)
        if not refresh:
            cached = self.cache.load(cache_path)
            if cached is not None:
                return cached

        data = request_json(f"{OPENALEX_BASE_URL}/authors", params=params)
        self.cache.save(cache_path, data)
        return data

    def fetch_name_discovery_page(
        self,
        *,
        query: str,
        page: int,
        per_page: int,
        topic_ids: list[str],
        refresh: bool = False,
    ) -> Any:
        topic_filter = "|".join(topic_ids)
        params = {
            "filter": (
                f"display_name.search:{query},"
                f"last_known_institutions.country_code:!IN,"
                f"topics.id:{topic_filter}"
            ),
            "sort": "cited_by_count:desc",
            "per-page": per_page,
            "page": page,
        }
        if OPENALEX_MAILTO:
            params["mailto"] = OPENALEX_MAILTO

        cache_name = f"{sanitize_id(query)}_page_{page}.json"
        cache_path = self.cache.path("discovery_queries", cache_name)
        if not refresh:
            cached = self.cache.load(cache_path)
            if cached is not None:
                return cached

        data = request_json(f"{OPENALEX_BASE_URL}/authors", params=params)
        self.cache.save(cache_path, data)
        return data

    def fetch_author_works(
        self,
        openalex_short_id: str,
        *,
        sort: str,
        per_page: int,
        refresh: bool = False,
    ) -> Any:
        safe_sort = sort.replace(":", "_")
        cache_path = self.cache.path("works", openalex_short_id, f"{safe_sort}.json")
        if not refresh:
            cached = self.cache.load(cache_path)
            if cached is not None:
                return cached

        params = {
            "filter": f"author.id:{openalex_short_id}",
            "sort": sort,
            "per-page": per_page,
        }
        if OPENALEX_MAILTO:
            params["mailto"] = OPENALEX_MAILTO

        data = request_json(f"{OPENALEX_BASE_URL}/works", params=params)
        self.cache.save(cache_path, data)
        return data


class OrcidClient:
    def __init__(self, cache_dir: Path) -> None:
        self.cache = JsonCache(cache_dir)

    def fetch_record(self, orcid_id: str, *, refresh: bool = False) -> Any:
        clean_orcid = orcid_id.replace("https://orcid.org/", "").strip()
        cache_path = self.cache.path(f"{clean_orcid}.json")
        if not refresh:
            cached = self.cache.load(cache_path)
            if cached is not None:
                return cached

        try:
            data = request_json(
                f"{ORCID_BASE_URL}/{clean_orcid}/record",
                headers={"Accept": "application/json"},
            )
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code in {404, 401, 403}:
                return None
            raise

        self.cache.save(cache_path, data)
        return data
