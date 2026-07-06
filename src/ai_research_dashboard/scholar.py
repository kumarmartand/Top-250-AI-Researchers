from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup


SCHOLAR_BASE_URL = "https://scholar.google.com/citations"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass
class ScholarProfile:
    summary: dict[str, Any]
    publications: list[dict[str, Any]]
    citations_by_year: list[dict[str, Any]]


def _new_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def _fetch_profile_page(
    session: requests.Session,
    user_id: str,
    *,
    cstart: int = 0,
    pagesize: int = 100,
    hl: str = "en",
) -> str:
    response = session.get(
        SCHOLAR_BASE_URL,
        params={"user": user_id, "hl": hl, "cstart": cstart, "pagesize": pagesize},
        timeout=30,
    )
    response.raise_for_status()
    return response.text


def _parse_metrics(soup: BeautifulSoup) -> dict[str, Any]:
    metrics: dict[str, Any] = {
        "citations_all": None,
        "citations_recent_builtin": None,
        "h_index_all": None,
        "h_index_recent_builtin": None,
        "i10_index_all": None,
        "i10_index_recent_builtin": None,
        "scholar_recent_since_year": None,
    }
    table = soup.select_one("#gsc_rsb_st")
    if table is None:
        return metrics

    headers = [header.get_text(strip=True) for header in table.select("thead th")]
    if len(headers) >= 3 and headers[2].startswith("Since "):
        try:
            metrics["scholar_recent_since_year"] = int(headers[2].replace("Since ", ""))
        except ValueError:
            metrics["scholar_recent_since_year"] = None

    label_map = {
        "citations": ("citations_all", "citations_recent_builtin"),
        "h-index": ("h_index_all", "h_index_recent_builtin"),
        "i10-index": ("i10_index_all", "i10_index_recent_builtin"),
    }
    for row in table.select("tbody tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.select("td")]
        if len(cells) < 3:
            continue
        label = cells[0].lower()
        if label not in label_map:
            continue
        first_key, second_key = label_map[label]
        try:
            metrics[first_key] = int(cells[1].replace(",", ""))
        except ValueError:
            metrics[first_key] = None
        try:
            metrics[second_key] = int(cells[2].replace(",", ""))
        except ValueError:
            metrics[second_key] = None
    return metrics


def _parse_summary(soup: BeautifulSoup, user_id: str) -> dict[str, Any]:
    name = soup.select_one("#gsc_prf_in")
    affiliation = soup.select_one(".gsc_prf_il")
    email = soup.select_one("#gsc_prf_ivh")
    interests = [node.get_text(" ", strip=True) for node in soup.select(".gsc_prf_inta")]

    verified_email_domain = None
    if email is not None:
        text = email.get_text(" ", strip=True)
        marker = "Verified email at "
        if marker in text:
            verified_email_domain = text.split(marker, 1)[1].split(" - ", 1)[0].strip()

    summary = {
        "name": name.get_text(" ", strip=True) if name else None,
        "current_affiliation": affiliation.get_text(" ", strip=True) if affiliation else None,
        "verified_email_domain": verified_email_domain,
        "scholar_interests": "|".join(interests),
        "scholar_profile_url": f"{SCHOLAR_BASE_URL}?hl=en&user={user_id}",
    }
    summary.update(_parse_metrics(soup))
    return summary


def _parse_histogram(soup: BeautifulSoup, researcher_id: str) -> list[dict[str, Any]]:
    years = [node.get_text(strip=True) for node in soup.select(".gsc_g_t")]
    counts = [node.get_text(strip=True) for node in soup.select(".gsc_g_al")]
    rows: list[dict[str, Any]] = []

    for year_text, cites_text in zip(years, counts):
        if not year_text.isdigit():
            continue
        try:
            citations = int(cites_text.replace(",", ""))
        except ValueError:
            continue
        rows.append(
            {
                "researcher_id": researcher_id,
                "year": int(year_text),
                "citations": citations,
            }
        )
    return rows


def _citation_id_from_href(href: str | None) -> str | None:
    if not href:
        return None
    parsed = urlparse(href)
    query = parse_qs(parsed.query)
    value = query.get("citation_for_view")
    if not value:
        return None
    return value[0]


def _parse_publication_row(row: BeautifulSoup, researcher_id: str) -> dict[str, Any] | None:
    title_node = row.select_one("a.gsc_a_at")
    if title_node is None:
        return None

    gray_lines = row.select(".gs_gray")
    citation_node = row.select_one("td.gsc_a_c a")
    year_node = row.select_one("td.gsc_a_y span")
    href = title_node.get("href")

    citation_count = 0
    if citation_node is not None:
        text = citation_node.get_text(strip=True)
        if text.isdigit():
            citation_count = int(text)

    publication_year = None
    if year_node is not None:
        text = year_node.get_text(strip=True)
        if text.isdigit():
            publication_year = int(text)

    return {
        "researcher_id": researcher_id,
        "citation_id": _citation_id_from_href(href),
        "title": title_node.get_text(" ", strip=True),
        "authors": gray_lines[0].get_text(" ", strip=True) if len(gray_lines) >= 1 else None,
        "venue_text": gray_lines[1].get_text(" ", strip=True) if len(gray_lines) >= 2 else None,
        "publication_year": publication_year,
        "citation_count": citation_count,
        "scholar_link": urljoin("https://scholar.google.com", href) if href else None,
    }


def _parse_publications(
    session: requests.Session,
    user_id: str,
    researcher_id: str,
    *,
    pagesize: int = 100,
    max_pages: int = 20,
) -> list[dict[str, Any]]:
    publications: list[dict[str, Any]] = []

    for page_index in range(max_pages):
        cstart = page_index * pagesize
        html = _fetch_profile_page(session, user_id, cstart=cstart, pagesize=pagesize)
        soup = BeautifulSoup(html, "html.parser")
        rows = soup.select("tr.gsc_a_tr")
        if not rows:
            break

        page_publications = []
        for row in rows:
            parsed = _parse_publication_row(row, researcher_id)
            if parsed is not None:
                page_publications.append(parsed)

        publications.extend(page_publications)
        if len(rows) < pagesize:
            break

    deduped: dict[tuple[str | None, str | None], dict[str, Any]] = {}
    for publication in publications:
        key = (publication.get("citation_id"), publication.get("title"))
        deduped[key] = publication

    return list(deduped.values())


def scrape_scholar_profile(user_id: str, researcher_id: str | None = None) -> ScholarProfile:
    researcher_key = researcher_id or user_id
    session = _new_session()
    first_page_html = _fetch_profile_page(session, user_id, cstart=0, pagesize=100)
    soup = BeautifulSoup(first_page_html, "html.parser")

    summary = _parse_summary(soup, user_id)
    publications = _parse_publications(session, user_id, researcher_key)
    citations_by_year = _parse_histogram(soup, researcher_key)

    return ScholarProfile(
        summary=summary,
        publications=publications,
        citations_by_year=citations_by_year,
    )
