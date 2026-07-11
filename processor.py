from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from config import (
    DATASET_DIR,
    DEFAULT_MIN_AI_RELEVANCE,
    DEFAULT_MIN_NAME_SIGNAL,
    DEFAULT_MIN_ORIGIN_SCORE,
    DEFAULT_ORIGIN_COMPONENT_WEIGHTS,
    DEFAULT_RANKING_WEIGHTS,
    OPENALEX_CACHE_DIR,
    ORCID_CACHE_DIR,
)

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT_DIR / "outputs"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.top250_ai.clients import JsonCache  # noqa: E402
from src.top250_ai.features import (  # noqa: E402
    combine_origin_components,
    compact_json,
    compute_ai_relevance_score,
    compute_coauthor_india_signal,
    compute_openalex_early_india_employment_signal,
    compute_openalex_india_affiliation_signal,
    compute_orcid_bio_signal,
    compute_orcid_education_signal,
    compute_orcid_employment_signal,
    compute_orcid_honor_signals,
    compute_recency_metrics,
    compute_weighted_ranking,
    confidence_band,
    dedupe_works,
    infer_latest_affiliation,
    parse_json_field,
    summarize_affiliation_countries,
    compute_name_signal,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Process cached researcher data into the final datasets.")
    parser.add_argument("--top-n", type=int, default=250)
    return parser.parse_args()


def load_cached_json(cache: JsonCache, *parts: str):
    return cache.load(cache.path(*parts))


def main() -> None:
    args = parse_args()
    candidate_path = DATASET_DIR / "candidates_resolved.parquet"
    if not candidate_path.exists():
        raise FileNotFoundError("Run resolver.py first to create candidates_resolved.parquet")

    candidates = pd.read_parquet(candidate_path)
    work_cache = JsonCache(OPENALEX_CACHE_DIR)
    orcid_cache = JsonCache(ORCID_CACHE_DIR)
    as_of_date = date.today()

    researcher_rows = []
    publication_rows = []
    yearly_rows = []

    for _, row in candidates.iterrows():
        openalex_short_id = str(row["openalex_short_id"])
        counts_by_year = parse_json_field(row["counts_by_year_json"], [])
        affiliations = parse_json_field(row["affiliations_json"], [])
        topics = parse_json_field(row["topics_json"], [])
        x_concepts = parse_json_field(row["x_concepts_json"], [])
        matched_queries = parse_json_field(row.get("matched_queries_json"), [])
        latest_affiliation_name, latest_affiliation_country = infer_latest_affiliation(affiliations)
        resolved_current_affiliation = row["current_affiliation"] if pd.notna(row["current_affiliation"]) else latest_affiliation_name
        resolved_current_country = row["current_country"] if pd.notna(row["current_country"]) else latest_affiliation_country

        works_recent = load_cached_json(work_cache, "works", openalex_short_id, "publication_year_desc.json") or {}
        works_top = load_cached_json(work_cache, "works", openalex_short_id, "cited_by_count_desc.json") or {}
        orcid_record = None
        if pd.notna(row["orcid"]) and str(row["orcid"]).strip():
            clean_orcid = str(row["orcid"]).replace("https://orcid.org/", "").strip()
            orcid_record = load_cached_json(orcid_cache, f"{clean_orcid}.json")

        ai_relevance_score = compute_ai_relevance_score(topics, x_concepts)
        name_signal = compute_name_signal(row["name"], matched_queries)
        india_affiliation_signal, india_affiliation_matches = compute_openalex_india_affiliation_signal(affiliations)
        india_employment_signal, india_employment_matches = compute_openalex_early_india_employment_signal(affiliations)
        education_signal, education_matches = compute_orcid_education_signal(orcid_record)
        orcid_employment_signal, orcid_employment_matches = compute_orcid_employment_signal(orcid_record)
        bio_signal, bio_matches = compute_orcid_bio_signal(orcid_record)
        honor_signals = compute_orcid_honor_signals(orcid_record)
        merged_works = dedupe_works(works_recent, works_top)
        coauthor_signal, coauthor_ratio = compute_coauthor_india_signal(merged_works, row["name"])

        origin_components = {
            "name_signal": name_signal,
            "education_in_india_signal": education_signal,
            "india_affiliation_signal": india_affiliation_signal,
            "india_employment_signal": max(india_employment_signal, orcid_employment_signal),
            "coauthor_india_signal": coauthor_signal,
            "bio_keyword_signal": bio_signal,
        }
        origin_score = combine_origin_components(origin_components, DEFAULT_ORIGIN_COMPONENT_WEIGHTS)
        origin_band = confidence_band(origin_score)
        recency = compute_recency_metrics(counts_by_year, as_of_date)

        affiliation_country_history = summarize_affiliation_countries(affiliations)
        is_outside_india = bool(resolved_current_country and resolved_current_country not in {"IN"})
        strong_origin_signals = sum(
            [
                name_signal >= DEFAULT_MIN_NAME_SIGNAL,
                education_signal > 0.0,
                bio_signal > 0.0,
                india_affiliation_signal >= 0.25 and name_signal >= 0.25,
                max(india_employment_signal, orcid_employment_signal) > 0.0 and name_signal >= 0.25,
                coauthor_signal >= 0.25 and name_signal >= 0.25,
            ]
        )
        probable_indian_origin = bool(
            strong_origin_signals >= 1 or (origin_score >= DEFAULT_MIN_ORIGIN_SCORE and name_signal >= 0.25)
        )
        eligible_for_default_ranking = bool(
            is_outside_india and ai_relevance_score >= DEFAULT_MIN_AI_RELEVANCE and probable_indian_origin
        )

        evidence = {
            "matched_queries": matched_queries,
            "india_affiliation_matches": india_affiliation_matches,
            "india_early_affiliation_matches": india_employment_matches,
            "orcid_education_matches": education_matches,
            "orcid_employment_matches": orcid_employment_matches,
            "bio_keyword_matches": bio_matches,
            "honors": honor_signals["honors_evidence"],
            "coauthor_india_ratio": round(coauthor_ratio, 4),
            "affiliation_country_history": affiliation_country_history,
        }

        researcher_rows.append(
            {
                "openalex_id": row["openalex_id"],
                "openalex_short_id": openalex_short_id,
                "name": row["name"],
                "orcid": row["orcid"],
                "openalex_current_affiliation": row["current_affiliation"],
                "openalex_current_country": row["current_country"],
                "current_affiliation": resolved_current_affiliation,
                "current_country": resolved_current_country,
                "total_citations": int(row["total_citations"]),
                "h_index": int(row["h_index"]),
                "i10_index": int(row["i10_index"]),
                "works_count": int(row["works_count"]),
                "two_year_mean_citedness": float(row["two_year_mean_citedness"]),
                "ai_relevance_score": ai_relevance_score,
                "name_signal": name_signal,
                "education_in_india_signal": education_signal,
                "india_affiliation_signal": india_affiliation_signal,
                "india_employment_signal": max(india_employment_signal, orcid_employment_signal),
                "coauthor_india_signal": coauthor_signal,
                "bio_keyword_signal": bio_signal,
                "origin_score": origin_score,
                "origin_confidence_band": origin_band,
                "awards_score": honor_signals["awards_score"],
                "fellowships_score": honor_signals["fellowships_score"],
                "award_count": int(honor_signals["award_count"]),
                "fellowship_count": int(honor_signals["fellowship_count"]),
                "honors_evidence_json": compact_json(honor_signals["honors_evidence"]),
                "origin_evidence_json": compact_json(evidence),
                "counts_by_year_json": compact_json(counts_by_year),
                "affiliations_json": compact_json(affiliations),
                "topics_json": compact_json(topics),
                "x_concepts_json": compact_json(x_concepts),
                "matched_queries_json": compact_json(matched_queries),
                "matched_query_count": int(row.get("matched_query_count") or len(matched_queries)),
                "affiliation_country_history": "|".join(affiliation_country_history),
                "is_outside_india": is_outside_india,
                "strong_origin_signal_count": int(strong_origin_signals),
                "probable_indian_origin": probable_indian_origin,
                "eligible_for_default_ranking": eligible_for_default_ranking,
                **recency,
            }
        )

        for item in counts_by_year:
            if not isinstance(item.get("year"), int):
                continue
            yearly_rows.append(
                {
                    "openalex_id": row["openalex_id"],
                    "name": row["name"],
                    "year": int(item["year"]),
                    "works_count": int(item.get("works_count") or 0),
                    "cited_by_count": int(item.get("cited_by_count") or 0),
                }
            )

        for work in merged_works:
            publication_rows.append(
                {
                    "openalex_id": row["openalex_id"],
                    "name": row["name"],
                    "work_id": work.get("id"),
                    "title": work.get("display_name"),
                    "publication_year": work.get("publication_year"),
                    "cited_by_count": int(work.get("cited_by_count") or 0),
                    "source": (((work.get("primary_location") or {}).get("source") or {}).get("display_name")),
                    "work_type": work.get("type"),
                    "is_open_access": ((work.get("open_access") or {}).get("is_oa")),
                    "work_url": work.get("id"),
                }
            )

    researchers = pd.DataFrame(researcher_rows)
    researchers = compute_weighted_ranking(
        researchers,
        ranking_weights=DEFAULT_RANKING_WEIGHTS,
        recency_window=5,
        origin_score_column="origin_score",
    )

    eligible = researchers[
        researchers["eligible_for_default_ranking"]
    ].copy()
    top = eligible.sort_values("ranking_score", ascending=False).head(args.top_n)

    researchers["in_default_top_250"] = researchers["openalex_id"].isin(set(top["openalex_id"]))
    rank_map = {
        author_id: rank
        for rank, author_id in enumerate(
            researchers.sort_values("ranking_score", ascending=False)["openalex_id"].tolist(),
            start=1,
        )
    }
    researchers["default_rank"] = researchers["openalex_id"].map(rank_map)
    top = researchers[researchers["in_default_top_250"]].sort_values("ranking_score", ascending=False).head(args.top_n).copy()

    publications = pd.DataFrame(publication_rows)
    if not publications.empty:
        publications = publications.drop_duplicates(subset=["openalex_id", "work_id"])
    yearly_metrics = pd.DataFrame(yearly_rows)

    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    researchers.sort_values("ranking_score", ascending=False).to_parquet(
        DATASET_DIR / "researchers_processed.parquet", index=False
    )
    if publications.empty:
        publications.to_parquet(DATASET_DIR / "publications_processed.parquet", index=False)
    else:
        publications.sort_values(["openalex_id", "cited_by_count"], ascending=[True, False]).to_parquet(
            DATASET_DIR / "publications_processed.parquet", index=False
        )
    if yearly_metrics.empty:
        yearly_metrics.to_parquet(DATASET_DIR / "yearly_metrics_processed.parquet", index=False)
    else:
        yearly_metrics.sort_values(["openalex_id", "year"]).to_parquet(
            DATASET_DIR / "yearly_metrics_processed.parquet", index=False
        )

    output_columns = [
        "default_rank",
        "name",
        "current_affiliation",
        "current_country",
        "total_citations",
        "h_index",
        "i10_index",
        "origin_score",
        "origin_confidence_band",
        "experience_years",
        "experience_bucket",
        "recent_citation_sum_3y",
        "recent_citation_sum_5y",
        "recent_citation_sum_7y",
        "recent_pub_count_3y",
        "recent_pub_count_5y",
        "recent_pub_count_7y",
        "recent_activity_ratio",
        "trajectory_score",
        "trajectory_band",
        "awards_score",
        "fellowships_score",
        "award_count",
        "fellowship_count",
        "ranking_score",
    ]
    top[output_columns].sort_values("default_rank").to_csv(
        OUTPUT_DIR / "default_top250_ai_researchers.csv",
        index=False,
    )

    print(f"Wrote {len(researchers)} processed researchers")
    print(f"Default Top {args.top_n} contains {int(researchers['in_default_top_250'].sum())} researchers")


if __name__ == "__main__":
    main()
