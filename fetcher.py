from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from config import (
    DATASET_DIR,
    MAX_ENRICHMENT_TARGETS,
    MAX_ORCID_TARGETS,
    OPENALEX_CACHE_DIR,
    ORCID_CACHE_DIR,
    RECENT_WORKS_LIMIT,
    TOP_WORKS_LIMIT,
)

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.top250_ai.clients import OpenAlexClient, OrcidClient  # noqa: E402
from src.top250_ai.features import (  # noqa: E402
    compute_name_signal,
    compute_openalex_india_affiliation_signal,
    parse_json_field,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch OpenAlex works and ORCID records for enrichment targets.")
    parser.add_argument("--max-candidates", type=int, default=MAX_ENRICHMENT_TARGETS)
    parser.add_argument("--max-orcid", type=int, default=MAX_ORCID_TARGETS)
    parser.add_argument("--top-work-targets", type=int, default=250)
    parser.add_argument("--refresh", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    candidate_path = DATASET_DIR / "candidates_resolved.parquet"
    if not candidate_path.exists():
        raise FileNotFoundError("Run resolver.py first to create candidates_resolved.parquet")

    frame = pd.read_parquet(candidate_path)
    frame["matched_queries"] = frame.get("matched_queries_json", "[]").apply(lambda value: parse_json_field(value, []))
    frame["name_signal"] = frame.apply(
        lambda row: compute_name_signal(row["name"], row["matched_queries"]),
        axis=1,
    )
    frame["india_affiliation_signal"] = frame["affiliations_json"].apply(
        lambda value: compute_openalex_india_affiliation_signal(parse_json_field(value, []))[0]
    )
    frame["query_signal"] = frame["matched_queries"].apply(lambda values: min(1.0, len(values) / 2.0))
    frame["provisional_origin_score"] = (
        frame["name_signal"] * 0.60
        + frame["india_affiliation_signal"] * 0.25
        + frame["query_signal"] * 0.15
    )

    targets = frame.sort_values(
        ["provisional_origin_score", "matched_query_count", "total_citations", "h_index"],
        ascending=[False, False, False, False],
        kind="mergesort",
    ).head(args.max_candidates)

    openalex = OpenAlexClient(OPENALEX_CACHE_DIR)
    orcid = OrcidClient(ORCID_CACHE_DIR)

    for index, (_, row) in enumerate(targets.iterrows(), start=1):
        openalex.fetch_author_works(
            row["openalex_short_id"],
            sort="publication_year:desc",
            per_page=RECENT_WORKS_LIMIT,
            refresh=args.refresh,
        )
        if index % 25 == 0:
            print(f"Fetched recent works for {index}/{len(targets)} candidates")

    top_work_targets = targets.head(min(args.top_work_targets, len(targets)))
    for index, (_, row) in enumerate(top_work_targets.iterrows(), start=1):
        openalex.fetch_author_works(
            row["openalex_short_id"],
            sort="cited_by_count:desc",
            per_page=TOP_WORKS_LIMIT,
            refresh=args.refresh,
        )
        if index % 25 == 0:
            print(f"Fetched top works for {index}/{len(top_work_targets)} candidates")

    orcid_targets = targets[targets["orcid"].notna()].head(args.max_orcid)
    for index, (_, row) in enumerate(orcid_targets.iterrows(), start=1):
        orcid.fetch_record(str(row["orcid"]), refresh=args.refresh)
        if index % 25 == 0:
            print(f"Fetched ORCID records for {index}/{len(orcid_targets)} candidates")

    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    target_path = DATASET_DIR / "enrichment_targets.parquet"
    targets.to_parquet(target_path, index=False)
    print(f"Wrote {len(targets)} enrichment targets to {target_path}")


if __name__ == "__main__":
    main()
