from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import requests

from config import (
    DATASET_DIR,
    OPENALEX_CACHE_DIR,
    OPENALEX_DISCOVERY_PAGES_PER_QUERY,
    OPENALEX_DISCOVERY_PER_PAGE,
    OPENALEX_DISCOVERY_QUERIES,
    OPENALEX_AI_TOPIC_IDS,
)

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.top250_ai.clients import OpenAlexClient  # noqa: E402
from src.top250_ai.features import compact_json  # noqa: E402


def persist_rows(rows: dict[str, dict]) -> None:
    if not rows:
        return
    frame = pd.DataFrame(rows.values()).sort_values(
        ["matched_query_count", "total_citations", "h_index", "works_count"],
        ascending=[False, False, False, False],
        kind="mergesort",
    )
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DATASET_DIR / "candidates_resolved.parquet"
    frame.to_parquet(output_path, index=False)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Discover Indian-origin AI researcher candidates from OpenAlex.")
    parser.add_argument("--pages-per-query", type=int, default=OPENALEX_DISCOVERY_PAGES_PER_QUERY)
    parser.add_argument("--per-page", type=int, default=OPENALEX_DISCOVERY_PER_PAGE)
    parser.add_argument("--refresh", action="store_true")
    return parser.parse_args()


def flatten_author(author: dict, *, matched_query: str) -> dict:
    last_known = (author.get("last_known_institutions") or [{}])[0]
    return {
        "openalex_id": author.get("id"),
        "openalex_short_id": (author.get("id") or "").split("/")[-1],
        "name": author.get("display_name"),
        "orcid": author.get("orcid"),
        "total_citations": int(author.get("cited_by_count") or 0),
        "works_count": int(author.get("works_count") or 0),
        "h_index": int((author.get("summary_stats") or {}).get("h_index") or 0),
        "i10_index": int((author.get("summary_stats") or {}).get("i10_index") or 0),
        "two_year_mean_citedness": float((author.get("summary_stats") or {}).get("2yr_mean_citedness") or 0.0),
        "current_affiliation": last_known.get("display_name"),
        "current_country": last_known.get("country_code"),
        "counts_by_year_json": compact_json(author.get("counts_by_year") or []),
        "affiliations_json": compact_json(author.get("affiliations") or []),
        "topics_json": compact_json(author.get("topics") or []),
        "x_concepts_json": compact_json(author.get("x_concepts") or []),
        "matched_queries_json": compact_json([matched_query]),
        "matched_query_count": 1,
        "raw_author_json": compact_json(author),
    }


def main() -> None:
    args = parse_args()
    client = OpenAlexClient(OPENALEX_CACHE_DIR)

    rows = {}
    for query in OPENALEX_DISCOVERY_QUERIES:
        for page in range(1, args.pages_per_query + 1):
            try:
                payload = client.fetch_name_discovery_page(
                    query=query,
                    page=page,
                    per_page=args.per_page,
                    topic_ids=list(OPENALEX_AI_TOPIC_IDS.values()),
                    refresh=args.refresh,
                )
            except requests.HTTPError as exc:
                print(f"Skipping query '{query}' page {page} after repeated API errors: {exc}")
                break
            for author in payload.get("results") or []:
                flattened = flatten_author(author, matched_query=query)
                existing = rows.get(flattened["openalex_id"])
                if existing is None:
                    rows[flattened["openalex_id"]] = flattened
                    continue

                matched_queries = json.loads(existing["matched_queries_json"])
                if query not in matched_queries:
                    matched_queries.append(query)
                existing["matched_queries_json"] = compact_json(sorted(set(matched_queries)))
                existing["matched_query_count"] = len(sorted(set(matched_queries)))

        print(f"Resolved query '{query}' -> {len(rows)} unique candidates so far")
        persist_rows(rows)
    frame = pd.DataFrame(rows.values()).sort_values(
        ["matched_query_count", "total_citations", "h_index", "works_count"],
        ascending=[False, False, False, False],
        kind="mergesort",
    )
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DATASET_DIR / "candidates_resolved.parquet"
    frame.to_parquet(output_path, index=False)

    print(f"Wrote {len(frame)} candidate researchers to {output_path}")


if __name__ == "__main__":
    main()
