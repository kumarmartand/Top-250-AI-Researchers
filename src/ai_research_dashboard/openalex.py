from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import requests


OPENALEX_BASE_URL = "https://api.openalex.org"
DEFAULT_AI_TOPIC_IDS = [
    "T12072",  # Machine Learning and Algorithms
    "T10181",  # Natural Language Processing Techniques
    "T10036",  # Advanced Neural Network Applications
    "T12549",  # Image and Object Detection Techniques
    "T12026",  # Explainable Artificial Intelligence (XAI)
    "T12031",  # Speech and dialogue systems
    "T10456",  # Multi-Agent Systems and Negotiation
    "T11689",  # Adversarial Robustness in Machine Learning
]


@dataclass
class OpenAlexCandidateRequest:
    per_page: int = 200
    pages: int = 5
    exclude_country: str = "IN"
    mailto: str | None = None
    topic_ids: Iterable[str] = tuple(DEFAULT_AI_TOPIC_IDS)


def fetch_ai_candidates(request: OpenAlexCandidateRequest) -> list[dict[str, object]]:
    session = requests.Session()
    rows: list[dict[str, object]] = []
    topic_filter = "|".join(request.topic_ids)

    for page in range(1, request.pages + 1):
        params = {
            "filter": (
                f"topics.id:{topic_filter},"
                f"last_known_institutions.country_code:!{request.exclude_country}"
            ),
            "sort": "cited_by_count:desc",
            "per-page": request.per_page,
            "page": page,
        }
        if request.mailto:
            params["mailto"] = request.mailto

        response = session.get(f"{OPENALEX_BASE_URL}/authors", params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()

        for author in payload.get("results", []):
            institution = (author.get("last_known_institutions") or [{}])[0]
            rows.append(
                {
                    "openalex_id": author.get("id"),
                    "name": author.get("display_name"),
                    "orcid": author.get("orcid"),
                    "current_affiliation": institution.get("display_name"),
                    "current_country": institution.get("country_code"),
                    "openalex_cited_by_count": author.get("cited_by_count"),
                    "openalex_h_index": (author.get("summary_stats") or {}).get("h_index"),
                    "openalex_i10_index": (author.get("summary_stats") or {}).get("i10_index"),
                }
            )

    return rows
