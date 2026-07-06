# AI Researcher Dashboard Research Note

Date: July 2, 2026

## Goal

Build a Streamlit dashboard for the **Top 250 AI researchers of Indian origin who are currently outside India**, using Google Scholar as the main metric source and adding defensible logic for:

- Indian-origin baseline
- Total citations, `h-index`, `i10-index`
- Experience from publication span
- Recent citations and publications over 3/5/7-year windows

## Short Answer

The best practical stack is:

1. **OpenAlex** for candidate generation and AI filtering
2. **Google Scholar public profiles** for citations, `h-index`, `i10-index`, yearly citations, and publication years
3. **ORCID + official university biography pages** for Indian-origin verification
4. **Streamlit** for the dashboard

Google Scholar is strong for headline metrics, but it is **not enough by itself** for:

- finding all AI researchers at scale
- verifying Indian origin
- reliably searching profiles by field without extra tooling

## What We Verified

### 1. Google Scholar public profile pages are scrapeable

For a known Scholar profile URL, we can directly extract:

- total citations
- recent citations
- `h-index`
- `i10-index`
- publication list
- publication years
- yearly citation histogram

We validated this on **Anima Anandkumar**:

- Profile: `https://scholar.google.com/citations?hl=en&user=bEcLezcAAAAJ`
- Citations: `75077`
- Recent citations: `67367`
- `h-index`: `105`
- recent `h-index`: `96`
- `i10-index`: `347`
- recent `i10-index`: `319`

### 2. Google Scholar’s built-in recent column is not enough for all recency views

As of **July 2, 2026**, the Scholar table header shows **`Since 2021`**.

That means Scholar gives:

- `All`
- `Since 2021`

This is useful, but it does **not** directly give custom windows like:

- last 3 years
- last 5 complete years
- last 7 complete years

So we should compute custom recency metrics from the **yearly citations histogram** and the **publication years**.

### 3. Google Scholar profile discovery is the main hard part

Scholar profile pages are public, but the old author-search flow is now less reliable because Google increasingly pushes author search behind login or anti-bot controls.

So production-grade profile discovery should use one of:

- a search API provider such as **SearchApi** or another Scholar-compatible search provider
- a curated seed list of Scholar profile URLs
- a semi-automated name + affiliation matching step

## Recommended Data Strategy

### Candidate generation

Do **not** start from Google Scholar alone.

Start from **OpenAlex**:

- filter authors currently **outside India**
- restrict to AI-related topics
- take a large candidate pool, for example top `1000-2000`

This creates a strong AI-first pool before we enrich with Scholar.

### AI filtering

Use a union of AI signals instead of one keyword.

Recommended AI inclusion signals:

- OpenAlex topics in AI / machine learning / NLP / computer vision / deep learning / reinforcement learning
- Google Scholar interests containing terms like `machine learning`, `artificial intelligence`, `deep learning`, `computer vision`, `natural language processing`
- recent publications in major AI venues if we later add venue logic

### Scholar enrichment

For each matched Scholar profile, collect:

- `scholar_user_id`
- `name`
- `affiliation`
- `verified_email_domain`
- `interests`
- `citations_all`
- `citations_recent_builtin`
- `h_index_all`
- `h_index_recent_builtin`
- `i10_index_all`
- `i10_index_recent_builtin`
- yearly citations histogram
- publication titles
- publication years
- publication-level citation totals

### Indian-origin verification

This should **not** be binary-only. Use a **confidence score**.

Recommended `indian_origin_confidence` score:

- `+4` ORCID shows undergraduate / graduate / PhD education in India
- `+3` official university bio explicitly mentions India / Indian / Indian-born / from India
- `+2` previous employment or long affiliation in India
- `+2` name heuristic strongly matches Indian naming patterns
- `+1` additional public evidence such as interviews, personal homepage, official CV

Suggested labels:

- `8-10`: strong confidence
- `5-7`: probable
- `3-4`: weak / needs review
- `0-2`: insufficient evidence

### Important rule

The dashboard should expose:

- `origin_confidence`
- `origin_evidence`
- `origin_review_status`

This is much safer than pretending origin is perfectly machine-detected.

## How To Operationalize “Indian Origin”

### Baseline signals requested by you

1. **Indian names / titles**
   - useful as a weak heuristic only
   - should never be the only criterion

2. **UG / Graduate / PhD from India**
   - this is one of the strongest structured signals
   - best collected from **ORCID** or official biography pages

3. **Anything else**
   - previous faculty/job roles in India
   - official biography mentions birthplace or nationality background
   - personal website / CV
   - interviews / lab profile pages

### Recommendation

Treat Indian origin as:

- `Likely Indian origin` if there is at least one **strong institutional signal**
- `Confirmed by evidence` if there are **two or more strong signals**

## Experience Logic

Your proposed experience logic is workable.

Recommended computation:

- `oldest_publication_year = min(publication_years)`
- `newest_publication_year = max(publication_years)`
- `active_span_years = newest_publication_year - oldest_publication_year + 1`

Optional extra metric:

- `career_age_years = current_year - oldest_publication_year + 1`

For your dashboard, the main displayed value should be `active_span_years`.

### Experience buckets

- `0-7`: Young / Fresher
- `8-15`: Young but Experienced
- `16+`: Very Experienced

## Recency Logic

### Best default

Use **complete calendar years** by default, because **2026** is partial on July 2, 2026.

So default windows should be:

- `3-year complete window`: `2023-2025`
- `5-year complete window`: `2021-2025`
- `7-year complete window`: `2019-2025`

Optional toggle:

- `Include 2026 YTD`

### Metrics to compute per window

For each of 3/5/7 years:

- `citations_window`
- `publications_window`
- `avg_citations_per_publication_window`

Good optional extras:

- `citation_growth_rate`
- `publication_growth_rate`
- `share_of_total_citations_from_window`

## Ranking Logic For Top 250

Do not rank only on total citations.

Recommended default leaderboard score:

- `35%` total Scholar citations
- `20%` Scholar `h-index`
- `10%` Scholar `i10-index`
- `20%` citations in recent 5-year complete window
- `10%` publications in recent 5-year complete window
- `5%` AI relevance score

Then require:

- `origin_confidence >= 5`
- current affiliation country is **not India**

This gives a more defensible **Top 250**.

## Minimum Dataset Schema

Recommended table: `researchers`

- `researcher_id`
- `name`
- `scholar_user_id`
- `scholar_profile_url`
- `openalex_id`
- `orcid`
- `current_affiliation`
- `current_country`
- `verified_email_domain`
- `scholar_interests`
- `ai_relevance_score`
- `indian_origin_confidence`
- `origin_review_status`
- `origin_evidence`
- `citations_all`
- `citations_recent_builtin`
- `h_index_all`
- `h_index_recent_builtin`
- `i10_index_all`
- `i10_index_recent_builtin`
- `oldest_publication_year`
- `newest_publication_year`
- `active_span_years`
- `experience_bucket`
- `citations_3y_complete`
- `citations_5y_complete`
- `citations_7y_complete`
- `publications_3y_complete`
- `publications_5y_complete`
- `publications_7y_complete`
- `citations_2026_ytd`
- `publications_2026_ytd`
- `leaderboard_score`
- `data_quality_notes`
- `last_refreshed_at`

Recommended table: `publications`

- `researcher_id`
- `citation_id`
- `title`
- `authors`
- `venue_text`
- `publication_year`
- `citation_count`
- `scholar_link`

Recommended table: `citations_by_year`

- `researcher_id`
- `year`
- `citations`

## Streamlit Dashboard Layout

### Page 1: Leaderboard

Show:

- rank
- name
- affiliation
- country
- total citations
- `h-index`
- `i10-index`
- citations in 5-year complete window
- publications in 5-year complete window
- experience bucket
- origin confidence

Filters:

- country
- experience bucket
- origin confidence threshold
- AI sub-area
- recent window selector: `3y`, `5y`, `7y`

### Page 2: Researcher Detail

Show:

- profile summary
- Indian-origin evidence panel
- publication timeline
- citations-per-year chart
- top publications table
- recent productivity summary

### Page 3: Methodology / Data Quality

Show:

- how origin confidence is computed
- how recency is computed
- which profiles were manually reviewed
- ambiguous cases needing review

## Build Recommendation

### Best production version

- **Python**
- **Streamlit**
- **OpenAlex API**
- **ORCID public API**
- Google Scholar scraping from public profile pages
- optional search API for Scholar profile discovery

### Best MVP

1. Start from a curated CSV of `100-300` likely AI researchers
2. Match Scholar profile URLs manually or semi-automatically
3. Scrape Scholar profile pages
4. Add ORCID / biography-based origin verification
5. Build the dashboard on top of local CSV / Parquet files

This is the fastest way to get to a real working dashboard.

## Risks

- Google Scholar has no official public API for this workflow
- profile discovery is the least stable step
- Indian-origin detection requires manual or semi-manual review
- citation counts are field-sensitive, so ranking should remain explicitly AI-scoped

## Recommended Next Build Step

Build in this order:

1. `data_sources.py` for OpenAlex / ORCID / Scholar profile scraping
2. `matching.py` for Scholar profile matching
3. `metrics.py` for origin score, experience bucket, and 3/5/7-year metrics
4. `app.py` for Streamlit

## Sources

- Google Scholar Profiles: https://scholar.google.com/intl/en/scholar/citations.html
- OpenAlex authors API: https://developers.openalex.org/api-reference/authors
- OpenAlex topics overview: https://help.openalex.org/hc/en-us/articles/24736129405719-Topics
- ORCID Public API: https://info.orcid.org/what-is-orcid/services/public-api/
- ORCID read-record tutorial: https://info.orcid.org/documentation/api-tutorials/api-tutorial-read-data-on-a-record/
- ORCID education support: https://support.orcid.org/hc/en-us/articles/360006973933-Add-an-education-or-qualification-to-your-ORCID-record
- SearchApi Google Scholar Author API: https://www.searchapi.io/docs/google-scholar-author
