# Top 250 AI Researcher Dashboard

Date: July 2, 2026

## What was built

- a local cached ranking pipeline
- an interactive Streamlit dashboard
- a default Top 250 export

## Actual methodology used

The production build does **not** scrape Google Scholar directly.

Instead it uses:

- **OpenAlex** for AI-topic discovery, citations, `h-index`, `i10-index`, yearly counts, and publication metadata
- **ORCID** public records for extra education, employment, and biography evidence when available

This was chosen because it is much more reliable for a working dashboard than large-scale live Scholar scraping.

## How the Top 250 is formed

### 1. Candidate discovery

The resolver builds a candidate pool of AI researchers who are currently outside India by combining:

- an AI-topic filter from OpenAlex
- a curated Indian surname / name query list
- current-affiliation country filter excluding `IN`

### 2. Indian-origin evidence model

Each researcher gets a transparent evidence score from:

- name signal
- education-in-India signal
- India affiliation history
- India employment history
- India co-author density
- India-related biography keywords

The dashboard exposes both:

- the final combined score
- the raw component values and evidence details

### 3. Experience and recency

The dashboard computes:

- `first_pub_year`
- `latest_pub_year`
- `experience_years`
- experience bucket
- recent citations and publications over `3 / 5 / 7` years
- recent activity ratio

### 4. Ranking

The final leaderboard is a weighted score over:

- total citations
- `h-index`
- `i10-index`
- Indian-origin score
- experience
- recent citations
- recent publications

Those weights can be changed live in the dashboard sidebar.

## What counts as “proof” in this dashboard

This build gives **auditable evidence**, not a hard claim of identity.

For each researcher the dashboard can show:

- the score contribution breakdown
- matched name-query hits
- India-linked affiliation and employment traces
- ORCID matches when available
- publication timeline
- recent-activity metrics

## Important caveat

This is a strong operational shortlist, but it is still based on public metadata and probabilistic inference.

That means:

- some OpenAlex author profiles may still contain merged-profile noise
- some true Indian-origin researchers may be missed
- some candidates still need manual review before being used for a formal report

The dashboard is designed to make that review easier by exposing the underlying evidence instead of hiding it.
