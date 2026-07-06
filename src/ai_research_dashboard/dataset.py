from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from .metrics import add_leaderboard_scores, compute_researcher_metrics, score_ai_relevance, score_indian_origin
from .scholar import scrape_scholar_profile


def build_dataset_from_seed(seed_df: pd.DataFrame, *, as_of_date: date | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    as_of_date = as_of_date or date.today()
    researcher_rows: list[dict[str, Any]] = []
    publication_rows: list[dict[str, Any]] = []
    citation_rows: list[dict[str, Any]] = []

    for _, seed_row in seed_df.iterrows():
        researcher_id = str(seed_row.get("researcher_id") or uuid4())
        scholar_user_id = str(seed_row["scholar_user_id"]).strip()
        profile = scrape_scholar_profile(scholar_user_id, researcher_id=researcher_id)

        summary = profile.summary
        derived_metrics = compute_researcher_metrics(
            summary,
            profile.publications,
            profile.citations_by_year,
            as_of_date=as_of_date,
        )
        origin_confidence = score_indian_origin(seed_row)
        ai_relevance_score = score_ai_relevance(summary.get("scholar_interests"), seed_row.get("ai_subarea"))

        researcher_rows.append(
            {
                "researcher_id": researcher_id,
                "name": seed_row.get("name") or summary.get("name"),
                "scholar_user_id": scholar_user_id,
                "scholar_profile_url": summary.get("scholar_profile_url"),
                "openalex_id": seed_row.get("openalex_id"),
                "orcid": seed_row.get("orcid"),
                "current_affiliation": seed_row.get("current_affiliation_override") or summary.get("current_affiliation"),
                "current_country": seed_row.get("current_country"),
                "verified_email_domain": summary.get("verified_email_domain"),
                "scholar_interests": summary.get("scholar_interests"),
                "ai_subarea": seed_row.get("ai_subarea"),
                "ai_relevance_score": ai_relevance_score,
                "indian_origin_confidence": origin_confidence,
                "origin_review_status": seed_row.get("origin_review_status"),
                "origin_evidence": seed_row.get("origin_evidence"),
                "citations_all": summary.get("citations_all"),
                "citations_recent_builtin": summary.get("citations_recent_builtin"),
                "h_index_all": summary.get("h_index_all"),
                "h_index_recent_builtin": summary.get("h_index_recent_builtin"),
                "i10_index_all": summary.get("i10_index_all"),
                "i10_index_recent_builtin": summary.get("i10_index_recent_builtin"),
                "scholar_recent_since_year": summary.get("scholar_recent_since_year"),
                "data_quality_notes": seed_row.get("data_quality_notes"),
                "last_refreshed_at": as_of_date.isoformat(),
                **derived_metrics,
            }
        )
        publication_rows.extend(profile.publications)
        citation_rows.extend(profile.citations_by_year)

    researchers = pd.DataFrame(researcher_rows)
    publications = pd.DataFrame(publication_rows)
    citations_by_year = pd.DataFrame(citation_rows)
    researchers = add_leaderboard_scores(researchers)

    if not publications.empty:
        publications = publications.sort_values(
            ["researcher_id", "publication_year", "citation_count"],
            ascending=[True, False, False],
            kind="mergesort",
        ).reset_index(drop=True)
    if not citations_by_year.empty:
        citations_by_year = citations_by_year.sort_values(
            ["researcher_id", "year"],
            ascending=[True, True],
            kind="mergesort",
        ).reset_index(drop=True)

    return researchers, publications, citations_by_year


def write_dashboard_data(
    output_dir: Path,
    researchers: pd.DataFrame,
    publications: pd.DataFrame,
    citations_by_year: pd.DataFrame,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    researchers.to_csv(output_dir / "researchers.csv", index=False)
    publications.to_csv(output_dir / "publications.csv", index=False)
    citations_by_year.to_csv(output_dir / "citations_by_year.csv", index=False)


def load_dashboard_data(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    researchers_path = data_dir / "researchers.csv"
    publications_path = data_dir / "publications.csv"
    citations_path = data_dir / "citations_by_year.csv"

    researchers = pd.read_csv(researchers_path) if researchers_path.exists() else pd.DataFrame()
    publications = pd.read_csv(publications_path) if publications_path.exists() else pd.DataFrame()
    citations_by_year = pd.read_csv(citations_path) if citations_path.exists() else pd.DataFrame()

    return researchers, publications, citations_by_year
