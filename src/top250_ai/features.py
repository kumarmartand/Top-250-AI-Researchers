from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any, Iterable

import pandas as pd

from config import (
    AI_CONCEPT_KEYWORDS,
    AWARD_KEYWORDS,
    CONFIDENCE_THRESHOLDS,
    DEFAULT_ORIGIN_COMPONENT_WEIGHTS,
    DEFAULT_RANKING_WEIGHTS,
    FELLOWSHIP_KEYWORDS,
    INDIA_COUNTRY_CODES,
    INDIAN_KEYWORDS,
    INDIAN_NAME_AMBIGUOUS_TOKENS,
    INDIAN_NAME_LAST_TOKENS,
    INDIAN_NAME_SUFFIXES,
    INDIAN_NAME_TOKENS,
    OPENALEX_AI_TOPIC_IDS,
    RECENCY_WINDOWS,
    TRAJECTORY_BAND_THRESHOLDS,
)


def parse_json_field(value: Any, fallback: Any) -> Any:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return fallback
    if isinstance(value, (dict, list)):
        return value
    text = str(value).strip()
    if not text:
        return fallback
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return fallback


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def normalize_text(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def tokenize_name(name: str | None) -> list[str]:
    return re.findall(r"[A-Za-z']+", normalize_text(name))


def compute_name_signal(name: str | None, matched_queries: Iterable[str] | None = None) -> float:
    tokens = tokenize_name(name)
    if not tokens:
        return 0.0

    exact_hits = sum(token in INDIAN_NAME_TOKENS for token in tokens)
    strong_last_token = tokens[-1] in INDIAN_NAME_LAST_TOKENS
    ambiguous_hits = sum(token in INDIAN_NAME_AMBIGUOUS_TOKENS for token in tokens)
    suffix_hits = sum(token.endswith(INDIAN_NAME_SUFFIXES) for token in tokens)
    normalized_queries = {normalize_text(query) for query in matched_queries or []}
    query_hits = sum(query in tokens for query in normalized_queries)

    score = 0.0
    if strong_last_token:
        score += 0.50
    elif ambiguous_hits >= 1:
        score += 0.15
    if exact_hits >= 1:
        score += 0.25
    if exact_hits >= 2:
        score += 0.15
    if suffix_hits >= 1:
        score += 0.10
    if query_hits >= 1:
        score += 0.15
    if query_hits >= 2:
        score += 0.10
    return min(score, 1.0)


def compute_ai_relevance_score(topics: list[dict[str, Any]], x_concepts: list[dict[str, Any]]) -> float:
    topic_ids = {topic.get("id", "").split("/")[-1] for topic in topics}
    matched_topics = len(topic_ids.intersection(set(OPENALEX_AI_TOPIC_IDS.values())))

    keyword_hits = 0
    for topic in topics:
        display_name = normalize_text(topic.get("display_name"))
        if any(keyword in display_name for keyword in AI_CONCEPT_KEYWORDS):
            keyword_hits += 1

    ai_concept_score = 0.0
    for concept in x_concepts:
        if normalize_text(concept.get("display_name")) == "artificial intelligence":
            ai_concept_score = max(ai_concept_score, float(concept.get("score") or 0.0))

    score = matched_topics * 12.0 + keyword_hits * 8.0 + ai_concept_score * 40.0
    return min(score, 100.0)


def affiliation_records_from_openalex(affiliations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for item in affiliations:
        institution = item.get("institution") or {}
        rows.append(
            {
                "display_name": institution.get("display_name"),
                "country_code": institution.get("country_code"),
                "years": item.get("years") or [],
            }
        )
    return rows


def infer_latest_affiliation(affiliations: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    latest_year = None
    latest_name = None
    latest_country = None
    for item in affiliation_records_from_openalex(affiliations):
        years = [year for year in item["years"] if isinstance(year, int)]
        if not years:
            continue
        candidate_year = max(years)
        if latest_year is None or candidate_year > latest_year:
            latest_year = candidate_year
            latest_name = item["display_name"]
            latest_country = item["country_code"]
    return latest_name, latest_country


def compute_openalex_india_affiliation_signal(affiliations: list[dict[str, Any]]) -> tuple[float, list[str]]:
    matches: list[str] = []
    india_hits = 0
    for item in affiliation_records_from_openalex(affiliations):
        if item["country_code"] in INDIA_COUNTRY_CODES:
            india_hits += 1
            if item["display_name"]:
                matches.append(item["display_name"])
    if india_hits == 0:
        return 0.0, []
    denominator = max(len(affiliations), 1)
    return min(1.0, india_hits / denominator * 2.0), sorted(set(matches))


def compute_openalex_early_india_employment_signal(affiliations: list[dict[str, Any]]) -> tuple[float, list[str]]:
    records = affiliation_records_from_openalex(affiliations)
    if not records:
        return 0.0, []

    earliest_year = None
    earliest_matches: list[str] = []
    for item in records:
        years = [year for year in item["years"] if isinstance(year, int)]
        if not years:
            continue
        year = min(years)
        if earliest_year is None or year < earliest_year:
            earliest_year = year
            earliest_matches = [item["display_name"]] if item["country_code"] in INDIA_COUNTRY_CODES else []
        elif year == earliest_year and item["country_code"] in INDIA_COUNTRY_CODES and item["display_name"]:
            earliest_matches.append(item["display_name"])

    return (1.0 if earliest_matches else 0.0), sorted(set(match for match in earliest_matches if match))


def _orcid_affiliation_groups(record: dict[str, Any], path_name: str) -> list[dict[str, Any]]:
    activities = record.get("activities-summary") or {}
    branch = activities.get(path_name) or {}
    return branch.get("affiliation-group") or []


def _extract_orcid_organizations(groups: list[dict[str, Any]], summary_key: str) -> list[dict[str, str | None]]:
    rows: list[dict[str, str | None]] = []
    for group in groups:
        for summary_wrapper in group.get("summaries") or []:
            summary = summary_wrapper.get(summary_key) or {}
            org = summary.get("organization") or {}
            address = org.get("address") or {}
            rows.append(
                {
                    "name": org.get("name"),
                    "country": address.get("country"),
                    "city": address.get("city"),
                    "region": address.get("region"),
                }
            )
    return rows


def _extract_orcid_affiliations(groups: list[dict[str, Any]], summary_key: str) -> list[dict[str, str | None]]:
    def to_text(value: Any) -> str | None:
        if isinstance(value, dict):
            if "value" in value:
                return value.get("value")
            return None
        if value is None:
            return None
        return str(value)

    rows: list[dict[str, str | None]] = []
    for group in groups:
        for summary_wrapper in group.get("summaries") or []:
            summary = summary_wrapper.get(summary_key) or {}
            org = summary.get("organization") or {}
            address = org.get("address") or {}
            rows.append(
                {
                    "source_type": summary_key.replace("-summary", ""),
                    "organization": org.get("name"),
                    "country": address.get("country"),
                    "city": address.get("city"),
                    "region": address.get("region"),
                    "role_title": to_text(summary.get("role-title")),
                    "department_name": to_text(summary.get("department-name")),
                    "url": to_text(summary.get("url")),
                }
            )
    return rows


def _matches_india_keywords(text: str | None) -> bool:
    normalized = normalize_text(text)
    return any(keyword in normalized for keyword in INDIAN_KEYWORDS)


def compute_orcid_education_signal(record: dict[str, Any] | None) -> tuple[float, list[str]]:
    if not record:
        return 0.0, []
    groups = _orcid_affiliation_groups(record, "educations")
    rows = _extract_orcid_organizations(groups, "education-summary")
    matches = []
    for row in rows:
        if row["country"] in INDIA_COUNTRY_CODES or _matches_india_keywords(row["name"]):
            if row["name"]:
                matches.append(row["name"])
    return (1.0 if matches else 0.0), sorted(set(matches))


def compute_orcid_employment_signal(record: dict[str, Any] | None) -> tuple[float, list[str]]:
    if not record:
        return 0.0, []
    groups = _orcid_affiliation_groups(record, "employments")
    rows = _extract_orcid_organizations(groups, "employment-summary")
    matches = []
    for row in rows:
        if row["country"] in INDIA_COUNTRY_CODES or _matches_india_keywords(row["name"]):
            if row["name"]:
                matches.append(row["name"])
    return (1.0 if matches else 0.0), sorted(set(matches))


def compute_orcid_bio_signal(record: dict[str, Any] | None) -> tuple[float, list[str]]:
    if not record:
        return 0.0, []
    person = record.get("person") or {}
    biography = (person.get("biography") or {}).get("content")
    matches = [keyword for keyword in INDIAN_KEYWORDS if keyword in normalize_text(biography)]
    if not matches:
        return 0.0, []
    return min(1.0, len(matches) / 3.0), sorted(set(matches))


def _collect_keyword_matches(text: str | None, keywords: list[str]) -> list[str]:
    normalized = normalize_text(text)
    return [keyword for keyword in keywords if keyword in normalized]


def compute_orcid_honor_signals(record: dict[str, Any] | None) -> dict[str, Any]:
    if not record:
        return {
            "awards_score": 0.0,
            "fellowships_score": 0.0,
            "award_count": 0,
            "fellowship_count": 0,
            "honors_evidence": {"awards": [], "fellowships": []},
        }

    entries: list[dict[str, str | None]] = []
    for path_name, summary_key in [
        ("distinctions", "distinction-summary"),
        ("memberships", "membership-summary"),
        ("services", "service-summary"),
        ("invited-positions", "invited-position-summary"),
        ("qualifications", "qualification-summary"),
    ]:
        groups = _orcid_affiliation_groups(record, path_name)
        entries.extend(_extract_orcid_affiliations(groups, summary_key))

    biography = ((record.get("person") or {}).get("biography") or {}).get("content")
    award_matches: list[str] = []
    fellowship_matches: list[str] = []

    for entry in entries:
        parts = [
            entry.get("organization"),
            entry.get("role_title"),
            entry.get("department_name"),
            entry.get("url"),
        ]
        joined = " | ".join(part for part in parts if part)
        if not joined:
            continue
        if _collect_keyword_matches(joined, AWARD_KEYWORDS):
            award_matches.append(joined)
        if _collect_keyword_matches(joined, FELLOWSHIP_KEYWORDS):
            fellowship_matches.append(joined)

    if biography:
        if _collect_keyword_matches(biography, AWARD_KEYWORDS):
            award_matches.append(f"Biography: {biography}")
        if _collect_keyword_matches(biography, FELLOWSHIP_KEYWORDS):
            fellowship_matches.append(f"Biography: {biography}")

    unique_awards = sorted(set(award_matches))
    unique_fellowships = sorted(set(fellowship_matches))
    award_count = len(unique_awards)
    fellowship_count = len(unique_fellowships)

    return {
        "awards_score": min(1.0, award_count / 3.0) * 100.0,
        "fellowships_score": min(1.0, fellowship_count / 2.0) * 100.0,
        "award_count": award_count,
        "fellowship_count": fellowship_count,
        "honors_evidence": {
            "awards": unique_awards[:10],
            "fellowships": unique_fellowships[:10],
        },
    }


def dedupe_works(*work_payloads: dict[str, Any]) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for payload in work_payloads:
        for work in (payload or {}).get("results") or []:
            work_id = work.get("id")
            if work_id:
                deduped[work_id] = work
    return list(deduped.values())


def compute_coauthor_india_signal(works: list[dict[str, Any]], researcher_name: str | None) -> tuple[float, float]:
    india_hits = 0
    total_hits = 0
    normalized_name = normalize_text(researcher_name)

    for work in works:
        for authorship in work.get("authorships") or []:
            author_name = normalize_text(((authorship.get("author") or {}).get("display_name")))
            if author_name and author_name == normalized_name:
                continue
            institutions = authorship.get("institutions") or []
            country_codes = {institution.get("country_code") for institution in institutions if institution.get("country_code")}
            if not country_codes:
                continue
            total_hits += 1
            if INDIA_COUNTRY_CODES.intersection(country_codes):
                india_hits += 1

    if total_hits == 0:
        return 0.0, 0.0

    ratio = india_hits / total_hits
    return min(1.0, ratio * 2.0), ratio


def compute_recency_metrics(counts_by_year: list[dict[str, Any]], as_of_date: date) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    current_year = as_of_date.year
    counts_map = {
        int(item["year"]): {
            "works_count": int(item.get("works_count") or 0),
            "cited_by_count": int(item.get("cited_by_count") or 0),
        }
        for item in counts_by_year
        if isinstance(item.get("year"), int)
    }

    valid_years = sorted(counts_map)
    first_pub_year = valid_years[0] if valid_years else None
    latest_pub_year = valid_years[-1] if valid_years else None
    experience_years = current_year - first_pub_year if first_pub_year else 0
    active_span_years = latest_pub_year - first_pub_year + 1 if first_pub_year and latest_pub_year else 0

    metrics["first_pub_year"] = first_pub_year
    metrics["latest_pub_year"] = latest_pub_year
    metrics["experience_years"] = experience_years
    metrics["active_span_years"] = active_span_years
    metrics["experience_bucket"] = bucket_experience(experience_years)

    for window in RECENCY_WINDOWS:
        start_year = current_year - window
        end_year = current_year - 1
        works_sum = 0
        citations_sum = 0
        for year in range(start_year, end_year + 1):
            item = counts_map.get(year, {"works_count": 0, "cited_by_count": 0})
            works_sum += item["works_count"]
            citations_sum += item["cited_by_count"]
        metrics[f"recent_pub_count_{window}y"] = works_sum
        metrics[f"recent_citation_sum_{window}y"] = citations_sum

    total_citations = sum(item["cited_by_count"] for item in counts_map.values())
    metrics["recent_activity_ratio"] = (
        metrics["recent_citation_sum_5y"] / total_citations if total_citations else 0.0
    )

    previous_start_year = current_year - 6
    previous_end_year = current_year - 4
    previous_pub_count_3y = 0
    previous_citation_sum_3y = 0
    for year in range(previous_start_year, previous_end_year + 1):
        item = counts_map.get(year, {"works_count": 0, "cited_by_count": 0})
        previous_pub_count_3y += item["works_count"]
        previous_citation_sum_3y += item["cited_by_count"]

    metrics["previous_pub_count_3y"] = previous_pub_count_3y
    metrics["previous_citation_sum_3y"] = previous_citation_sum_3y

    recent_pub_count_3y = metrics["recent_pub_count_3y"]
    recent_citation_sum_3y = metrics["recent_citation_sum_3y"]

    pub_momentum = (
        (recent_pub_count_3y - previous_pub_count_3y) / max(recent_pub_count_3y + previous_pub_count_3y, 1)
    )
    citation_momentum = (
        (recent_citation_sum_3y - previous_citation_sum_3y)
        / max(recent_citation_sum_3y + previous_citation_sum_3y, 1)
    )

    metrics["publication_momentum_3y"] = pub_momentum
    metrics["citation_momentum_3y"] = citation_momentum
    trajectory_score = (
        ((citation_momentum + 1.0) / 2.0) * 45.0
        + ((pub_momentum + 1.0) / 2.0) * 30.0
        + min(metrics["recent_activity_ratio"] / 0.40, 1.0) * 25.0
    )
    metrics["trajectory_score"] = trajectory_score
    metrics["trajectory_band"] = classify_trajectory(trajectory_score)
    return metrics


def bucket_experience(experience_years: int) -> str:
    if experience_years <= 7:
        return "Young / Fresher"
    if experience_years <= 15:
        return "Young but Experienced"
    return "Very Experienced"


def classify_trajectory(trajectory_score: float) -> str:
    if trajectory_score >= TRAJECTORY_BAND_THRESHOLDS["accelerating"]:
        return "Accelerating"
    if trajectory_score >= TRAJECTORY_BAND_THRESHOLDS["stable"]:
        return "Stable"
    return "Legacy-heavy"


def combine_origin_components(
    components: dict[str, float],
    weights: dict[str, float] | None = None,
) -> float:
    weights = weights or DEFAULT_ORIGIN_COMPONENT_WEIGHTS
    weight_sum = sum(max(value, 0.0) for value in weights.values()) or 1.0
    total = 0.0
    for key, raw_score in components.items():
        total += max(weights.get(key, 0.0), 0.0) * max(min(raw_score, 1.0), 0.0)
    return total / weight_sum * 100.0


def confidence_band(origin_score: float) -> str:
    if origin_score >= CONFIDENCE_THRESHOLDS["high"]:
        return "High"
    if origin_score >= CONFIDENCE_THRESHOLDS["medium"]:
        return "Medium"
    return "Low"


def min_max_normalize(series: pd.Series, *, log_scale: bool = False, cap: float | None = None) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce").fillna(0.0)
    if cap is not None:
        numeric = numeric.clip(upper=cap)
    if log_scale:
        numeric = numeric.apply(lambda value: math.log1p(max(value, 0.0)))
    minimum = numeric.min()
    maximum = numeric.max()
    if maximum == minimum:
        return pd.Series(0.0, index=series.index)
    return (numeric - minimum) / (maximum - minimum)


def compute_weighted_ranking(
    frame: pd.DataFrame,
    *,
    ranking_weights: dict[str, float],
    recency_window: int,
    origin_score_column: str = "origin_score",
) -> pd.DataFrame:
    result = frame.copy()

    zero_series = pd.Series(0.0, index=result.index)
    components = {
        "total_citations": min_max_normalize(result["total_citations"], log_scale=True)
        if "total_citations" in result
        else zero_series,
        "h_index": min_max_normalize(result["h_index"], log_scale=True) if "h_index" in result else zero_series,
        "i10_index": min_max_normalize(result["i10_index"], log_scale=True) if "i10_index" in result else zero_series,
        "origin_score": min_max_normalize(result[origin_score_column]) if origin_score_column in result else zero_series,
        "experience_years": min_max_normalize(result["experience_years"], cap=35.0)
        if "experience_years" in result
        else zero_series,
        "recent_citations": min_max_normalize(
            result[f"recent_citation_sum_{recency_window}y"],
            log_scale=True,
        )
        if f"recent_citation_sum_{recency_window}y" in result
        else zero_series,
        "recent_publications": min_max_normalize(
            result[f"recent_pub_count_{recency_window}y"],
            log_scale=True,
        )
        if f"recent_pub_count_{recency_window}y" in result
        else zero_series,
        "trajectory_score": min_max_normalize(result["trajectory_score"]) if "trajectory_score" in result else zero_series,
        "awards_score": min_max_normalize(result["awards_score"]) if "awards_score" in result else zero_series,
        "fellowships_score": min_max_normalize(result["fellowships_score"])
        if "fellowships_score" in result
        else zero_series,
    }

    weight_sum = sum(max(value, 0.0) for value in ranking_weights.values()) or 1.0
    final_score = pd.Series(0.0, index=result.index)
    for key in ranking_weights:
        normalized = components.get(key, zero_series)
        contribution = normalized * max(ranking_weights.get(key, 0.0), 0.0) / weight_sum
        result[f"contribution_{key}"] = contribution
        final_score = final_score + contribution

    result["ranking_score"] = final_score * 100.0
    return result


def summarize_affiliation_countries(affiliations: list[dict[str, Any]]) -> list[str]:
    countries = []
    for record in affiliation_records_from_openalex(affiliations):
        if record["country_code"]:
            countries.append(record["country_code"])
    return sorted(set(countries))
