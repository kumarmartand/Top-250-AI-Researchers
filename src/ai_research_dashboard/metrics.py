from __future__ import annotations

from datetime import date
from typing import Iterable

import pandas as pd


ORIGIN_WEIGHTS = {
    "has_indian_name_signal": 2,
    "has_india_degree_signal": 4,
    "has_india_bio_signal": 3,
    "has_india_employment_signal": 2,
    "has_other_public_signal": 1,
}

AI_KEYWORDS = {
    "machine learning",
    "artificial intelligence",
    "deep learning",
    "computer vision",
    "natural language processing",
    "reinforcement learning",
    "generative ai",
    "neural",
}


def _is_plausible_publication_year(year: int, *, as_of_date: date) -> bool:
    return 1900 <= year <= as_of_date.year


def complete_window_bounds(as_of_date: date, window_years: int) -> tuple[int, int]:
    end_year = as_of_date.year - 1
    start_year = end_year - window_years + 1
    return start_year, end_year


def bucket_experience(active_span_years: int | None) -> str:
    if active_span_years is None or active_span_years <= 0:
        return "Unknown"
    if active_span_years <= 7:
        return "Young / Fresher"
    if active_span_years <= 15:
        return "Young but Experienced"
    return "Very Experienced"


def score_indian_origin(seed_row: pd.Series) -> int:
    override = seed_row.get("origin_confidence_override")
    if pd.notna(override):
        return max(0, min(10, int(float(override))))

    total = 0
    for column, weight in ORIGIN_WEIGHTS.items():
        raw_value = seed_row.get(column, 0)
        try:
            enabled = bool(int(raw_value))
        except (TypeError, ValueError):
            enabled = str(raw_value).strip().lower() in {"true", "yes", "y"}
        if enabled:
            total += weight
    return max(0, min(10, total))


def score_ai_relevance(interests: str | None, ai_subarea: str | None) -> int:
    text = " ".join(filter(None, [interests, ai_subarea])).lower()
    hits = sum(1 for keyword in AI_KEYWORDS if keyword in text)
    if hits == 0 and ai_subarea:
        return 6
    if hits == 0:
        return 3
    return min(10, 5 + hits)


def sum_citations_in_window(
    citation_rows: Iterable[dict[str, object]],
    *,
    start_year: int,
    end_year: int,
) -> int:
    total = 0
    for row in citation_rows:
        year = row.get("year")
        citations = row.get("citations")
        if not isinstance(year, int) or not isinstance(citations, int):
            continue
        if start_year <= year <= end_year:
            total += citations
    return total


def count_publications_in_window(
    publication_rows: Iterable[dict[str, object]],
    *,
    start_year: int,
    end_year: int,
    as_of_date: date,
) -> int:
    total = 0
    for row in publication_rows:
        year = row.get("publication_year")
        if (
            isinstance(year, int)
            and _is_plausible_publication_year(year, as_of_date=as_of_date)
            and start_year <= year <= end_year
        ):
            total += 1
    return total


def compute_researcher_metrics(
    summary: dict[str, object],
    publication_rows: list[dict[str, object]],
    citation_rows: list[dict[str, object]],
    *,
    as_of_date: date,
) -> dict[str, object]:
    years = [
        row["publication_year"]
        for row in publication_rows
        if isinstance(row.get("publication_year"), int)
        and _is_plausible_publication_year(row["publication_year"], as_of_date=as_of_date)
    ]
    oldest_year = min(years) if years else None
    newest_year = max(years) if years else None
    active_span_years = None
    if oldest_year is not None and newest_year is not None:
        active_span_years = newest_year - oldest_year + 1

    metrics: dict[str, object] = {
        "oldest_publication_year": oldest_year,
        "newest_publication_year": newest_year,
        "active_span_years": active_span_years,
        "experience_bucket": bucket_experience(active_span_years),
        "citations_2026_ytd": sum_citations_in_window(
            citation_rows,
            start_year=as_of_date.year,
            end_year=as_of_date.year,
        ),
        "publications_2026_ytd": count_publications_in_window(
            publication_rows,
            start_year=as_of_date.year,
            end_year=as_of_date.year,
            as_of_date=as_of_date,
        ),
    }

    for window in (3, 5, 7):
        start_year, end_year = complete_window_bounds(as_of_date, window)
        metrics[f"citations_{window}y_complete"] = sum_citations_in_window(
            citation_rows,
            start_year=start_year,
            end_year=end_year,
        )
        metrics[f"publications_{window}y_complete"] = count_publications_in_window(
            publication_rows,
            start_year=start_year,
            end_year=end_year,
            as_of_date=as_of_date,
        )

    citations_5y = metrics["citations_5y_complete"] or 0
    publications_5y = metrics["publications_5y_complete"] or 0
    metrics["avg_citations_per_publication_5y_complete"] = (
        citations_5y / publications_5y if publications_5y else 0.0
    )
    return metrics


def _normalized(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce").fillna(0.0)
    minimum = numeric.min()
    maximum = numeric.max()
    if maximum == minimum:
        return pd.Series(1.0, index=series.index)
    return (numeric - minimum) / (maximum - minimum)


def add_leaderboard_scores(researchers: pd.DataFrame) -> pd.DataFrame:
    weighted = (
        0.35 * _normalized(researchers["citations_all"])
        + 0.20 * _normalized(researchers["h_index_all"])
        + 0.10 * _normalized(researchers["i10_index_all"])
        + 0.20 * _normalized(researchers["citations_5y_complete"])
        + 0.10 * _normalized(researchers["publications_5y_complete"])
        + 0.05 * _normalized(researchers["ai_relevance_score"])
    )
    result = researchers.copy()
    result["leaderboard_score"] = weighted.round(6)
    return result
