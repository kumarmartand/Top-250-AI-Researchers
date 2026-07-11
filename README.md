# Top-250-AI-Researchers

This project builds a local, cached ranking dashboard for the **Top 250 probable AI researchers of Indian origin who are currently outside India**.

## What this build does

- discovers a large AI-focused researcher candidate pool from **OpenAlex**
  - candidate discovery is now **name-targeted** against a curated Indian surname/name lexicon plus AI-topic filters
- enriches selected candidates with:
  - OpenAlex author metrics
  - OpenAlex work records
  - public ORCID records when available
- computes:
  - total citations
  - `h-index`
  - `i10-index`
  - experience years and bucket
  - recent citations and publications over 3 / 5 / 7-year windows
  - trajectory from recent-vs-prior 3-year momentum
  - awards and fellowships from public ORCID evidence when available
  - a transparent, probabilistic Indian-origin score
- writes local cached datasets to Parquet and JSON
- serves an interactive Streamlit dashboard where ranking weights can be changed live

## Why this does not scrape Google Scholar

This build intentionally does **not** scrape Google Scholar directly.

Reasons:

- Google Scholar has no official public API for this workflow.
- Scraping it at scale is brittle and can break with login walls, CAPTCHA, or IP limits.
- A dashboard that must keep working is better served by **OpenAlex** and **ORCID** as the production backbone.

The dashboard still covers the requested researcher-quality parameters:

- citations
- `h-index`
- `i10-index`
- experience
- recent activity
- trajectory
- awards and fellowships
- Indian-origin evidence

## Core files

- [config.py](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/config.py)
- [resolver.py](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/resolver.py)
- [fetcher.py](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/fetcher.py)
- [processor.py](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/processor.py)
- [streamlit_app.py](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/streamlit_app.py)

## Dataset outputs

The pipeline writes to `work/datasets/`:

- `candidates_resolved.parquet`
- `enrichment_targets.parquet`
- `researchers_processed.parquet`
- `yearly_metrics_processed.parquet`
- `publications_processed.parquet`

Raw API responses are cached under `work/cache/`.

## Setup

```bash
python3 -m venv work/.venv
source work/.venv/bin/activate
pip install -r requirements.txt
```

## Run the full pipeline

### 1. Discover AI candidates

```bash
source work/.venv/bin/activate
python resolver.py
```

### 2. Fetch enrichment data

```bash
source work/.venv/bin/activate
python fetcher.py
```

### 3. Build processed datasets and default Top 250

```bash
source work/.venv/bin/activate
python processor.py
python scripts/refresh_benchmark_validation.py
```

### 4. Launch the dashboard

```bash
source work/.venv/bin/activate
streamlit run streamlit_app.py
```

## Refresh behavior

- All pipeline stages support local JSON caching.
- Re-running the scripts is incremental unless `--refresh` is supplied.
- The Streamlit app never calls live APIs during page load. It only reads local Parquet data.

## What “Indian origin” means in this build

This is a **probabilistic evidence score**, not a definitive claim.

The score is built from multiple inspectable components:

- name-based signal
- matched name-query hits used during candidate discovery
- education-in-India signal from public ORCID data when available
- India-based affiliation history
- India-based employment history
- India-related biography keywords when available
- co-author density with India-based institutions
- awards evidence from public ORCID distinctions and biography text
- fellowship evidence from public ORCID distinctions, memberships, and biography text
- trajectory from recent-vs-prior 3-year citation and publication momentum

The dashboard exposes the component scores, their weights, and the evidence behind them.

## Important limits

- This ranking is only as complete as the AI candidate pool discovered from OpenAlex.
- Indian-origin classification is inferential and should be treated cautiously.
- ORCID education/employment data are often incomplete or absent.
- ORCID awards and fellowships are also sparse, so those fields should be read as "evidence found publicly" rather than "complete honors history."
- OpenAlex affiliation history is publication-affiliation history, not guaranteed degree history.
- OpenAlex author identities can still contain profile-merging noise, so the dashboard is designed to expose evidence rather than hide it.

## Sources

- [OpenAlex Authors API](https://developers.openalex.org/api-reference/authors)
- [OpenAlex Works API](https://developers.openalex.org/api-reference/works)
- [ORCID Public API](https://info.orcid.org/what-is-orcid/services/public-api/)
- [Benchmark validated output](/Users/martandsingh/Documents/Codex/2026-07-02/do-one-thing-i-need-to/top%20250%20Researchers/outputs/top250_ai_researchers_benchmark_validated.csv)
