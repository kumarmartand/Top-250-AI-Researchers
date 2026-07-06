from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import (  # noqa: E402
    BENCHMARK_VALIDATION_WEIGHTS,
    DATASET_DIR,
    DEFAULT_BENCHMARK_RANKING_WEIGHT,
    DEFAULT_RANKING_WEIGHTS,
)
from src.top250_ai.features import min_max_normalize  # noqa: E402


BENCHMARK_DIR = ROOT_DIR / "work" / "benchmarks"
OUTPUT_DIR = ROOT_DIR / "outputs"

CSRANKINGS_COMPLETE_YEARS = (2021, 2025)
CSRANKINGS_AI_AREAS = {
    "aaai",
    "ijcai",
    "cvpr",
    "eccv",
    "iccv",
    "icml",
    "iclr",
    "kdd",
    "nips",
    "acl",
    "emnlp",
    "naacl",
    "sigir",
    "www",
}
COMMON_LAST_NAMES = {
    "agrawal",
    "agarwal",
    "bhat",
    "goyal",
    "gupta",
    "jain",
    "joshi",
    "kumar",
    "mishra",
    "mittal",
    "nair",
    "patel",
    "rao",
    "reddy",
    "sen",
    "shah",
    "sharma",
    "singh",
}
AFFILIATION_STOPWORDS = {
    "academy",
    "and",
    "artificial",
    "at",
    "center",
    "centre",
    "college",
    "computer",
    "corporation",
    "data",
    "department",
    "electrical",
    "engineering",
    "for",
    "foundation",
    "group",
    "in",
    "inc",
    "institute",
    "institutes",
    "intelligence",
    "lab",
    "labs",
    "limited",
    "llc",
    "ltd",
    "national",
    "of",
    "research",
    "school",
    "science",
    "sciences",
    "state",
    "technology",
    "technological",
    "the",
    "university",
}
BIOMEDICAL_KEYWORDS = {
    "biomedical",
    "cancer",
    "clinic",
    "clinical",
    "health",
    "hospital",
    "medicine",
    "medical",
    "nursing",
    "oncology",
    "pathology",
    "pharma",
    "public health",
    "radiology",
}
AI_INSTITUTION_HINTS = {
    "agi",
    "ai",
    "amazon",
    "anthropic",
    "caltech",
    "carnegie",
    "cornell",
    "data",
    "deepmind",
    "electrical and computer engineering",
    "google",
    "information",
    "johns hopkins",
    "massachusetts institute of technology",
    "meta",
    "microsoft",
    "mit",
    "nanyang",
    "nvidia",
    "openai",
    "princeton",
    "school of engineering",
    "stanford",
    "systems",
    "tencent",
    "university of washington",
}
CSRANKINGS_FILES = (
    BENCHMARK_DIR / "csrankings_publications.csv",
    BENCHMARK_DIR / "csrankings_author_info.csv",
)
CLARIVATE_FILE = BENCHMARK_DIR / "clarivate_hcr_2025_computer_science.csv"
ELSEVIER_CAREER_FILE = BENCHMARK_DIR / "elsevier_top2_career_2024.xlsx"
ELSEVIER_SINGLE_FILE = BENCHMARK_DIR / "elsevier_top2_singleyr_2024.xlsx"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark-validate and reshuffle the AI Top 250 list.")
    parser.add_argument("--top-n", type=int, default=250)
    return parser.parse_args()


def asciify(value: str | None) -> str:
    return unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")


def name_tokens(name: str | None) -> list[str]:
    text = asciify(name)
    text = text.replace("0001", " ").replace("0002", " ").replace("0003", " ")
    if "," in text:
        parts = [part.strip() for part in text.split(",", 1)]
        if len(parts) == 2:
            text = f"{parts[1]} {parts[0]}"
    return re.findall(r"[A-Za-z]+", text.lower())


def normalize_name(name: str | None) -> str:
    return " ".join(name_tokens(name))


def first_last_key(name: str | None) -> str:
    tokens = name_tokens(name)
    if len(tokens) < 2:
        return ""
    return f"{tokens[0]}|{tokens[-1]}"


def affiliation_tokens(value: str | None) -> set[str]:
    return {
        token
        for token in re.findall(r"[A-Za-z]+", asciify(value).lower())
        if len(token) >= 3 and token not in AFFILIATION_STOPWORDS
    }


def affiliation_similarity(left: str | None, right: str | None) -> float:
    left_tokens = affiliation_tokens(left)
    right_tokens = affiliation_tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def is_common_two_token_name(name: str | None) -> bool:
    tokens = name_tokens(name)
    return len(tokens) <= 2 and bool(tokens) and tokens[-1] in COMMON_LAST_NAMES


def has_biomedical_signal(value: str | None) -> bool:
    text = asciify(value).lower()
    return any(keyword in text for keyword in BIOMEDICAL_KEYWORDS)


def has_ai_institution_signal(value: str | None) -> bool:
    text = asciify(value).lower()
    return any(keyword in text for keyword in AI_INSTITUTION_HINTS)


def build_researcher_index(researchers: pd.DataFrame) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    by_name: dict[str, list[int]] = defaultdict(list)
    by_first_last: dict[str, list[int]] = defaultdict(list)
    for idx, row in researchers.iterrows():
        by_name[str(row["normalized_name"])].append(idx)
        by_first_last[str(row["first_last_key"])].append(idx)
    return by_name, by_first_last


def load_csrankings_files() -> tuple[pd.DataFrame, pd.DataFrame]:
    info_frame: pd.DataFrame | None = None
    pubs_frame: pd.DataFrame | None = None

    for path in CSRANKINGS_FILES:
        if not path.exists():
            raise FileNotFoundError(f"Missing benchmark file: {path}")
        sample = pd.read_csv(path, nrows=5)
        if {"name", "affiliation"}.issubset(sample.columns):
            info_frame = pd.read_csv(path)
        elif {"name", "dept", "area", "count", "adjustedcount", "year"}.issubset(sample.columns):
            pubs_frame = pd.read_csv(path)

    if info_frame is None or pubs_frame is None:
        raise RuntimeError("Could not identify the two CSRankings CSV layouts in work/benchmarks/")

    return info_frame, pubs_frame


def apply_csrankings_matches(researchers: pd.DataFrame) -> pd.DataFrame:
    info_frame, pubs_frame = load_csrankings_files()
    pubs_frame = pubs_frame[pubs_frame["area"].isin(CSRANKINGS_AI_AREAS)].copy()
    recent_start, recent_end = CSRANKINGS_COMPLETE_YEARS
    recent_frame = pubs_frame[pubs_frame["year"].between(recent_start, recent_end)].copy()

    lifetime = pubs_frame.groupby("name").agg(
        csr_ai_lifetime_pubs=("count", "sum"),
        csr_ai_lifetime_adjusted_pubs=("adjustedcount", "sum"),
    )
    recent = recent_frame.groupby("name").agg(
        csr_ai_recent_pubs=("count", "sum"),
        csr_ai_recent_adjusted_pubs=("adjustedcount", "sum"),
    )
    aggregated = (
        lifetime.merge(recent, left_index=True, right_index=True, how="left")
        .fillna(0.0)
        .reset_index()
        .merge(info_frame[["name", "affiliation"]].drop_duplicates("name"), on="name", how="left")
    )

    by_name, by_first_last = build_researcher_index(researchers)
    matches: dict[int, dict[str, Any]] = {}

    for _, row in aggregated.iterrows():
        normalized = normalize_name(row["name"])
        candidates = by_name.get(normalized, [])
        if not candidates:
            key = first_last_key(row["name"])
            if key and len(by_first_last.get(key, [])) == 1:
                candidates = by_first_last[key]
        if not candidates:
            continue

        best_idx = max(
            candidates,
            key=lambda idx: affiliation_similarity(row.get("affiliation"), researchers.loc[idx, "current_affiliation"]),
        )
        similarity = affiliation_similarity(row.get("affiliation"), researchers.loc[best_idx, "current_affiliation"])
        if len(candidates) > 1 and similarity < 0.14:
            continue

        existing = matches.get(best_idx)
        candidate_score = float(row["csr_ai_recent_pubs"]) + float(row["csr_ai_lifetime_pubs"]) / 100.0
        existing_score = -1.0
        if existing:
            existing_score = float(existing["csr_ai_recent_pubs"]) + float(existing["csr_ai_lifetime_pubs"]) / 100.0
        if existing is None or candidate_score > existing_score:
            matches[best_idx] = {
                "csr_match_name": row["name"],
                "csr_match_affiliation": row.get("affiliation"),
                "csr_ai_lifetime_pubs": float(row["csr_ai_lifetime_pubs"]),
                "csr_ai_lifetime_adjusted_pubs": float(row["csr_ai_lifetime_adjusted_pubs"]),
                "csr_ai_recent_pubs": float(row["csr_ai_recent_pubs"]),
                "csr_ai_recent_adjusted_pubs": float(row["csr_ai_recent_adjusted_pubs"]),
                "csr_affiliation_similarity": similarity,
            }

    researchers["in_csrankings_ai"] = False
    researchers["csr_ai_lifetime_pubs"] = 0.0
    researchers["csr_ai_lifetime_adjusted_pubs"] = 0.0
    researchers["csr_ai_recent_pubs"] = 0.0
    researchers["csr_ai_recent_adjusted_pubs"] = 0.0
    researchers["csr_match_name"] = ""
    researchers["csr_match_affiliation"] = ""

    for idx, match in matches.items():
        researchers.at[idx, "in_csrankings_ai"] = True
        for key, value in match.items():
            researchers.at[idx, key] = value

    return researchers


def apply_clarivate_matches(researchers: pd.DataFrame) -> pd.DataFrame:
    if not CLARIVATE_FILE.exists():
        raise FileNotFoundError(f"Missing benchmark file: {CLARIVATE_FILE}")

    clarivate = pd.read_csv(CLARIVATE_FILE)
    by_name, by_first_last = build_researcher_index(researchers)
    matches: dict[int, dict[str, Any]] = {}

    for _, row in clarivate.iterrows():
        normalized = normalize_name(row["full_name"])
        candidates = by_name.get(normalized, [])
        if not candidates:
            key = first_last_key(row["full_name"])
            if key and len(by_first_last.get(key, [])) == 1:
                candidates = by_first_last[key]
        if not candidates:
            continue

        best_idx = max(
            candidates,
            key=lambda idx: affiliation_similarity(row.get("affiliation"), researchers.loc[idx, "current_affiliation"]),
        )
        similarity = affiliation_similarity(row.get("affiliation"), researchers.loc[best_idx, "current_affiliation"])
        if len(candidates) > 1 and similarity < 0.14:
            continue

        matches[best_idx] = {
            "clarivate_match_name": row["full_name"],
            "clarivate_match_affiliation": row.get("affiliation", ""),
            "clarivate_match_category": row.get("category", ""),
        }

    researchers["in_clarivate_hcr_cs_2025"] = False
    researchers["clarivate_match_name"] = ""
    researchers["clarivate_match_affiliation"] = ""
    researchers["clarivate_match_category"] = ""

    for idx, match in matches.items():
        researchers.at[idx, "in_clarivate_hcr_cs_2025"] = True
        for key, value in match.items():
            researchers.at[idx, key] = value

    return researchers


def stream_elsevier_rows(
    workbook_path: Path,
    researchers: pd.DataFrame,
    *,
    source_label: str,
) -> dict[int, dict[str, Any]]:
    if not workbook_path.exists():
        raise FileNotFoundError(f"Missing benchmark file: {workbook_path}")

    by_name, by_first_last = build_researcher_index(researchers)
    wb = load_workbook(workbook_path, read_only=True)
    ws = wb["Data"]

    candidate_rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
    source_name_counts: dict[str, int] = defaultdict(int)
    header_index: dict[str, int] | None = None

    for row_number, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if row_number == 1:
            header_index = {str(column): idx for idx, column in enumerate(row)}
            continue
        assert header_index is not None

        benchmark_name = row[header_index["authfull"]]
        normalized = normalize_name(benchmark_name)
        candidates = by_name.get(normalized, [])
        relaxed_match = False
        if not candidates:
            key = first_last_key(benchmark_name)
            if key and len(by_first_last.get(key, [])) == 1:
                candidates = by_first_last[key]
                relaxed_match = True
        if not candidates:
            continue

        source_name_counts[normalized] += 1
        institution = row[header_index["inst_name"]]
        country = row[header_index["cntry"]]
        rank = int(row[header_index["rank (ns)"]])

        for idx in candidates:
            candidate_rows[idx].append(
                {
                    "source_label": source_label,
                    "benchmark_name": benchmark_name,
                    "benchmark_institution": institution,
                    "benchmark_country": country,
                    "benchmark_rank": rank,
                    "name_similarity": 0.9 if relaxed_match else 1.0,
                    "affiliation_similarity": affiliation_similarity(
                        institution,
                        researchers.loc[idx, "current_affiliation"],
                    ),
                    "biomedical_signal": has_biomedical_signal(institution),
                    "ai_institution_signal": has_ai_institution_signal(institution),
                    "source_name_count": 0,
                    "normalized_name": normalized,
                }
            )

    finalized: dict[int, dict[str, Any]] = {}
    for idx, items in candidate_rows.items():
        for item in items:
            item["source_name_count"] = source_name_counts[item["normalized_name"]]

        best = sorted(
            items,
            key=lambda item: (
                item["biomedical_signal"],
                -item["affiliation_similarity"],
                item["benchmark_rank"],
            ),
        )[0]

        supportive_match = bool(
            researchers.loc[idx, "in_csrankings_ai"] or researchers.loc[idx, "in_clarivate_hcr_cs_2025"]
        )
        exact_name = best["name_similarity"] >= 0.99
        name_is_distinct = not is_common_two_token_name(researchers.loc[idx, "name"])
        accept = (
            best["affiliation_similarity"] >= 0.15
            or (
                exact_name
                and supportive_match
                and not best["biomedical_signal"]
            )
            or (
                best["source_name_count"] == 1
                and exact_name
                and not best["biomedical_signal"]
                and (
                    len(name_tokens(researchers.loc[idx, "name"])) >= 3
                    or best["ai_institution_signal"]
                    or name_is_distinct
                )
            )
        )

        if accept:
            finalized[idx] = best

    return finalized


def apply_elsevier_matches(researchers: pd.DataFrame) -> pd.DataFrame:
    career_matches = stream_elsevier_rows(
        ELSEVIER_CAREER_FILE,
        researchers,
        source_label="elsevier_career_top2_2024",
    )
    single_matches = stream_elsevier_rows(
        ELSEVIER_SINGLE_FILE,
        researchers,
        source_label="elsevier_singleyr_top2_2024",
    )

    for prefix in ("elsevier_career", "elsevier_singleyr"):
        researchers[f"in_{prefix}_top2_2024"] = False
        researchers[f"{prefix}_match_name"] = ""
        researchers[f"{prefix}_match_institution"] = ""
        researchers[f"{prefix}_match_country"] = ""
        researchers[f"{prefix}_match_rank"] = pd.NA
        researchers[f"{prefix}_affiliation_similarity"] = 0.0

    for idx, match in career_matches.items():
        researchers.at[idx, "in_elsevier_career_top2_2024"] = True
        researchers.at[idx, "elsevier_career_match_name"] = match["benchmark_name"]
        researchers.at[idx, "elsevier_career_match_institution"] = match["benchmark_institution"]
        researchers.at[idx, "elsevier_career_match_country"] = match["benchmark_country"]
        researchers.at[idx, "elsevier_career_match_rank"] = match["benchmark_rank"]
        researchers.at[idx, "elsevier_career_affiliation_similarity"] = match["affiliation_similarity"]

    for idx, match in single_matches.items():
        researchers.at[idx, "in_elsevier_singleyr_top2_2024"] = True
        researchers.at[idx, "elsevier_singleyr_match_name"] = match["benchmark_name"]
        researchers.at[idx, "elsevier_singleyr_match_institution"] = match["benchmark_institution"]
        researchers.at[idx, "elsevier_singleyr_match_country"] = match["benchmark_country"]
        researchers.at[idx, "elsevier_singleyr_match_rank"] = match["benchmark_rank"]
        researchers.at[idx, "elsevier_singleyr_affiliation_similarity"] = match["affiliation_similarity"]

    return researchers


def apply_benchmark_scoring(researchers: pd.DataFrame) -> pd.DataFrame:
    score = pd.Series(0.0, index=researchers.index)
    score += researchers["in_elsevier_career_top2_2024"].astype(float) * BENCHMARK_VALIDATION_WEIGHTS["elsevier_career_top2"]
    score += researchers["in_elsevier_singleyr_top2_2024"].astype(float) * BENCHMARK_VALIDATION_WEIGHTS["elsevier_single_year_top2"]
    score += researchers["in_csrankings_ai"].astype(float) * BENCHMARK_VALIDATION_WEIGHTS["csrankings_ai_presence"]
    score += researchers["in_clarivate_hcr_cs_2025"].astype(float) * BENCHMARK_VALIDATION_WEIGHTS["clarivate_hcr_computer_science"]

    researchers["benchmark_validation_score"] = score
    researchers["benchmark_source_count"] = (
        researchers[
            [
                "in_elsevier_career_top2_2024",
                "in_elsevier_singleyr_top2_2024",
                "in_csrankings_ai",
                "in_clarivate_hcr_cs_2025",
            ]
        ]
        .astype(int)
        .sum(axis=1)
    )

    evidence_rows = []
    for _, row in researchers.iterrows():
        evidence = {
            "csrankings": None,
            "clarivate_hcr_2025_computer_science": None,
            "elsevier_career_top2_2024": None,
            "elsevier_singleyr_top2_2024": None,
        }
        if row["in_csrankings_ai"]:
            evidence["csrankings"] = {
                "matched_name": row["csr_match_name"],
                "matched_affiliation": row["csr_match_affiliation"],
                "ai_lifetime_pubs": int(row["csr_ai_lifetime_pubs"]),
                "ai_recent_pubs_2021_2025": int(row["csr_ai_recent_pubs"]),
            }
        if row["in_clarivate_hcr_cs_2025"]:
            evidence["clarivate_hcr_2025_computer_science"] = {
                "matched_name": row["clarivate_match_name"],
                "category": row["clarivate_match_category"],
                "affiliation": row["clarivate_match_affiliation"],
            }
        if row["in_elsevier_career_top2_2024"]:
            evidence["elsevier_career_top2_2024"] = {
                "matched_name": row["elsevier_career_match_name"],
                "institution": row["elsevier_career_match_institution"],
                "country": row["elsevier_career_match_country"],
                "rank": None if pd.isna(row["elsevier_career_match_rank"]) else int(row["elsevier_career_match_rank"]),
            }
        if row["in_elsevier_singleyr_top2_2024"]:
            evidence["elsevier_singleyr_top2_2024"] = {
                "matched_name": row["elsevier_singleyr_match_name"],
                "institution": row["elsevier_singleyr_match_institution"],
                "country": row["elsevier_singleyr_match_country"],
                "rank": None if pd.isna(row["elsevier_singleyr_match_rank"]) else int(row["elsevier_singleyr_match_rank"]),
            }
        evidence_rows.append(json.dumps(evidence, ensure_ascii=False, separators=(",", ":")))

    researchers["benchmark_evidence_json"] = evidence_rows
    return researchers


def apply_validated_ranking(researchers: pd.DataFrame) -> pd.DataFrame:
    result = researchers.copy()
    base_weight_sum = sum(max(value, 0.0) for value in DEFAULT_RANKING_WEIGHTS.values()) or 1.0
    total_weight = base_weight_sum + DEFAULT_BENCHMARK_RANKING_WEIGHT
    normalized_benchmark = min_max_normalize(result["benchmark_validation_score"])
    result["contribution_benchmark_validation"] = normalized_benchmark * DEFAULT_BENCHMARK_RANKING_WEIGHT / total_weight
    result["validated_ranking_score"] = (
        result["ranking_score"] * base_weight_sum / total_weight
        + result["contribution_benchmark_validation"] * 100.0
    )
    result = result.sort_values("validated_ranking_score", ascending=False).reset_index(drop=True)
    return result


def derive_display_identity(researchers: pd.DataFrame) -> pd.DataFrame:
    result = researchers.copy()
    display_affiliations: list[str | None] = []
    display_countries: list[str | None] = []

    for _, row in result.iterrows():
        current_affiliation = row.get("current_affiliation")
        current_country = row.get("current_country")
        benchmark_affiliation = (
            row.get("csr_match_affiliation")
            or row.get("elsevier_singleyr_match_institution")
            or row.get("elsevier_career_match_institution")
            or row.get("clarivate_match_affiliation")
        )
        benchmark_country = (
            row.get("elsevier_singleyr_match_country")
            or row.get("elsevier_career_match_country")
            or current_country
        )

        use_benchmark_affiliation = False
        if pd.isna(current_affiliation) or not str(current_affiliation).strip():
            use_benchmark_affiliation = bool(benchmark_affiliation)
        elif has_biomedical_signal(str(current_affiliation)) and row.get("in_csrankings_ai"):
            use_benchmark_affiliation = bool(benchmark_affiliation)

        display_affiliations.append(benchmark_affiliation if use_benchmark_affiliation else current_affiliation)
        if (pd.isna(current_country) or not str(current_country).strip()) and benchmark_country:
            display_countries.append(str(benchmark_country).upper())
        else:
            display_countries.append(current_country)

    result["display_affiliation"] = display_affiliations
    result["display_country"] = display_countries
    return result


def dedupe_for_output(frame: pd.DataFrame) -> pd.DataFrame:
    deduped = frame.copy()
    deduped["normalized_name"] = deduped["name"].map(normalize_name)
    deduped = deduped.sort_values("validated_ranking_score", ascending=False)
    deduped = deduped.drop_duplicates(subset=["normalized_name"], keep="first")
    deduped = deduped.drop(columns=["normalized_name"])
    return deduped.reset_index(drop=True)


def write_report(top250: pd.DataFrame, researchers: pd.DataFrame) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = OUTPUT_DIR / "top250_ai_researchers_benchmark_validated_report.md"

    top25 = top250[
        [
            "validated_rank",
            "name",
            "display_affiliation",
            "display_country",
            "validated_ranking_score",
            "benchmark_validation_score",
            "benchmark_source_count",
            "total_citations",
            "h_index",
            "recent_citation_sum_5y",
        ]
    ].head(25)

    strong_overlap = top250[top250["benchmark_source_count"] >= 2][
        [
            "name",
            "display_affiliation",
            "benchmark_source_count",
            "in_csrankings_ai",
            "in_elsevier_career_top2_2024",
            "in_elsevier_singleyr_top2_2024",
            "in_clarivate_hcr_cs_2025",
        ]
    ].head(15)

    current_date = date.today().isoformat()
    lines = [
        "# Benchmark-Validated Top 250 AI Researchers",
        "",
        f"Date: {current_date}",
        "",
        "## What changed",
        "",
        "This reshuffle keeps the original OpenAlex + ORCID score as the base ranking and adds a benchmark-validation layer from external authoritative lists.",
        "",
        "Benchmark sources used:",
        "",
        "- Stanford/Elsevier top-2% scientists dataset, August 2025 update: career-long and single-year 2024 tables",
        "- CSRankings official AI-area faculty data",
        "- Clarivate Highly Cited Researchers 2025, Computer Science category",
        "",
        "Default reshuffle formula:",
        "",
        f"- Base ranking score weight: {sum(DEFAULT_RANKING_WEIGHTS.values()):.0f}",
        f"- Benchmark-validation weight: {DEFAULT_BENCHMARK_RANKING_WEIGHT:.0f}",
        "",
        "Benchmark-validation sub-score:",
        "",
        f"- Elsevier career top-2% match: {BENCHMARK_VALIDATION_WEIGHTS['elsevier_career_top2']:.0f}",
        f"- Elsevier single-year top-2% match: {BENCHMARK_VALIDATION_WEIGHTS['elsevier_single_year_top2']:.0f}",
        f"- CSRankings AI faculty match: {BENCHMARK_VALIDATION_WEIGHTS['csrankings_ai_presence']:.0f}",
        f"- Clarivate HCR Computer Science match: {BENCHMARK_VALIDATION_WEIGHTS['clarivate_hcr_computer_science']:.0f}",
        "",
        "## Overlap summary",
        "",
        f"- Eligible researchers scored: {len(researchers):,}",
        f"- Final Top 250 rows after name dedupe: {len(top250):,}",
        f"- Top 250 with at least one benchmark match: {int((top250['benchmark_source_count'] >= 1).sum()):,}",
        f"- Top 250 with at least two benchmark matches: {int((top250['benchmark_source_count'] >= 2).sum()):,}",
        f"- Top 250 in CSRankings AI: {int(top250['in_csrankings_ai'].sum()):,}",
        f"- Top 250 in Elsevier career top-2%: {int(top250['in_elsevier_career_top2_2024'].sum()):,}",
        f"- Top 250 in Elsevier single-year top-2%: {int(top250['in_elsevier_singleyr_top2_2024'].sum()):,}",
        f"- Top 250 in Clarivate HCR Computer Science 2025: {int(top250['in_clarivate_hcr_cs_2025'].sum()):,}",
        "",
        "## High-confidence trajectory checks",
        "",
        "The names below intersect at least two benchmark sources inside the reshuffled Top 250.",
        "",
        "| Name | Affiliation | Benchmarks matched | CSRankings | Elsevier Career | Elsevier Single-Year | Clarivate |",
        "| --- | --- | ---: | --- | --- | --- | --- |",
    ]

    for _, row in strong_overlap.iterrows():
        lines.append(
            "| "
            + " | ".join(
                [
                    str(row["name"]),
                    str(row["display_affiliation"] or "NA"),
                    str(int(row["benchmark_source_count"])),
                    "Yes" if row["in_csrankings_ai"] else "No",
                    "Yes" if row["in_elsevier_career_top2_2024"] else "No",
                    "Yes" if row["in_elsevier_singleyr_top2_2024"] else "No",
                    "Yes" if row["in_clarivate_hcr_cs_2025"] else "No",
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Top 25 preview",
            "",
            "| Rank | Name | Affiliation | Country | Final Score | Benchmark Score | Benchmark Sources | Citations | H-index | Recent Citations (5y) |",
            "| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    for _, row in top25.iterrows():
        lines.append(
            "| "
            + " | ".join(
                [
                    str(int(row["validated_rank"])),
                    str(row["name"]),
                    str(row["display_affiliation"] or "NA"),
                    str(row["display_country"] or "NA"),
                    f"{float(row['validated_ranking_score']):.2f}",
                    f"{float(row['benchmark_validation_score']):.2f}",
                    str(int(row["benchmark_source_count"])),
                    f"{int(row['total_citations']):,}",
                    f"{int(row['h_index']):,}",
                    f"{int(row['recent_citation_sum_5y']):,}",
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- The benchmark overlap is directional evidence, not a perfect identity proof. Exact and near-exact name matching can still be noisy for common names.",
            "- Elsevier top-2% covers all science, so institution and source-consistency heuristics were used to suppress obvious non-AI false positives.",
            "- Clarivate was only pulled for the official 2025 Computer Science category in this pass; AI researchers listed under Cross-Field are not fully counted here.",
            "- The reshuffled CSV should be treated as a stronger shortlist than the original export, but still benefits from manual review before external circulation.",
            "",
        ]
    )

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main() -> None:
    args = parse_args()
    researchers_path = DATASET_DIR / "researchers_processed.parquet"
    if not researchers_path.exists():
        raise FileNotFoundError("Run processor.py first to create researchers_processed.parquet")

    researchers = pd.read_parquet(researchers_path).copy()
    researchers["normalized_name"] = researchers["name"].map(normalize_name)
    researchers["first_last_key"] = researchers["name"].map(first_last_key)
    researchers = researchers[researchers["eligible_for_default_ranking"]].copy().reset_index(drop=True)

    researchers = apply_csrankings_matches(researchers)
    researchers = apply_clarivate_matches(researchers)
    researchers = apply_elsevier_matches(researchers)
    researchers = apply_benchmark_scoring(researchers)
    researchers = apply_validated_ranking(researchers)
    researchers = derive_display_identity(researchers)

    researchers["validated_rank"] = researchers.index + 1
    researchers["validated_rank_delta"] = researchers["default_rank"] - researchers["validated_rank"]

    top250 = dedupe_for_output(researchers).head(args.top_n).copy()
    top250["validated_rank"] = range(1, len(top250) + 1)
    top250["validated_rank_delta"] = top250["default_rank"] - top250["validated_rank"]

    csv_path = OUTPUT_DIR / "top250_ai_researchers_benchmark_validated.csv"
    top250.sort_values("validated_rank").to_csv(csv_path, index=False)
    report_path = write_report(top250, researchers)

    enriched = pd.read_parquet(researchers_path)
    merge_columns = [
        "openalex_id",
        "display_affiliation",
        "display_country",
        "in_csrankings_ai",
        "csr_ai_lifetime_pubs",
        "csr_ai_lifetime_adjusted_pubs",
        "csr_ai_recent_pubs",
        "csr_ai_recent_adjusted_pubs",
        "csr_match_name",
        "csr_match_affiliation",
        "in_clarivate_hcr_cs_2025",
        "clarivate_match_name",
        "clarivate_match_affiliation",
        "clarivate_match_category",
        "in_elsevier_career_top2_2024",
        "elsevier_career_match_name",
        "elsevier_career_match_institution",
        "elsevier_career_match_country",
        "elsevier_career_match_rank",
        "elsevier_career_affiliation_similarity",
        "in_elsevier_singleyr_top2_2024",
        "elsevier_singleyr_match_name",
        "elsevier_singleyr_match_institution",
        "elsevier_singleyr_match_country",
        "elsevier_singleyr_match_rank",
        "elsevier_singleyr_affiliation_similarity",
        "benchmark_validation_score",
        "benchmark_source_count",
        "benchmark_evidence_json",
        "contribution_benchmark_validation",
        "validated_ranking_score",
        "validated_rank",
        "validated_rank_delta",
    ]
    enriched = enriched.merge(researchers[merge_columns], on="openalex_id", how="left")
    enriched.to_parquet(researchers_path, index=False)

    print(f"Wrote {csv_path}")
    print(f"Wrote {report_path}")
    print(f"Matched {int((top250['benchmark_source_count'] >= 1).sum())} of the final Top {len(top250)} to at least one benchmark")
    print(f"Matched {int((top250['benchmark_source_count'] >= 2).sum())} of the final Top {len(top250)} to at least two benchmarks")


if __name__ == "__main__":
    main()
