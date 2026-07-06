from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from src.ai_research_dashboard.dataset import load_dashboard_data


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "work" / "data"


def format_number(value: object) -> str:
    if value is None or pd.isna(value):
        return "NA"
    return f"{int(value):,}"


def main() -> None:
    st.set_page_config(
        page_title="AI Researchers of Indian Origin",
        layout="wide",
    )

    st.title("AI Researchers of Indian Origin Abroad")
    st.caption(
        "Seed-based MVP for a Top 250 AI researcher dashboard using Google Scholar "
        "metrics plus origin, experience, and recency logic."
    )

    if not DATA_DIR.exists():
        st.error(
            "Dataset directory not found. Build the seed dataset first with "
            "`python scripts/build_seed_dataset.py --seed-file work/sample_seed_researchers.csv --output-dir work/data`."
        )
        return

    researchers, publications, citations_by_year = load_dashboard_data(DATA_DIR)
    if researchers.empty:
        st.warning("No researcher rows were found in work/data/researchers.csv.")
        return

    researchers = researchers.copy()
    publications = publications.copy()
    citations_by_year = citations_by_year.copy()

    st.sidebar.header("Filters")
    search_text = st.sidebar.text_input("Name or affiliation")
    country_options = sorted(
        value for value in researchers["current_country"].fillna("Unknown").unique().tolist()
    )
    selected_countries = st.sidebar.multiselect(
        "Current country",
        options=country_options,
        default=country_options,
    )
    bucket_options = sorted(
        value for value in researchers["experience_bucket"].fillna("Unknown").unique().tolist()
    )
    selected_buckets = st.sidebar.multiselect(
        "Experience bucket",
        options=bucket_options,
        default=bucket_options,
    )
    subarea_options = sorted(
        value for value in researchers["ai_subarea"].fillna("Unknown").unique().tolist()
    )
    selected_subareas = st.sidebar.multiselect(
        "AI sub-area",
        options=subarea_options,
        default=subarea_options,
    )
    min_origin_confidence = st.sidebar.slider(
        "Minimum origin confidence",
        min_value=0,
        max_value=10,
        value=0,
    )
    recency_window = st.sidebar.selectbox(
        "Recency window",
        options=[3, 5, 7],
        format_func=lambda value: f"{value}-year complete window",
    )
    sort_field = st.sidebar.selectbox(
        "Sort leaderboard by",
        options=[
            "leaderboard_score",
            "citations_all",
            f"citations_{recency_window}y_complete",
            "h_index_all",
            "i10_index_all",
            f"publications_{recency_window}y_complete",
        ],
    )
    top_n = st.sidebar.slider("Rows to show", min_value=10, max_value=250, value=50, step=10)

    filtered = researchers[
        researchers["current_country"].fillna("Unknown").isin(selected_countries)
        & researchers["experience_bucket"].fillna("Unknown").isin(selected_buckets)
        & researchers["ai_subarea"].fillna("Unknown").isin(selected_subareas)
        & (researchers["indian_origin_confidence"].fillna(0) >= min_origin_confidence)
    ].copy()

    if search_text:
        lowered = search_text.strip().lower()
        filtered = filtered[
            filtered["name"].fillna("").str.lower().str.contains(lowered)
            | filtered["current_affiliation"].fillna("").str.lower().str.contains(lowered)
        ]

    filtered = filtered.sort_values(sort_field, ascending=False, kind="mergesort").reset_index(drop=True)
    filtered["rank"] = filtered.index + 1

    st.subheader("Leaderboard")
    leaderboard_columns = [
        "rank",
        "name",
        "current_affiliation",
        "current_country",
        "citations_all",
        "h_index_all",
        "i10_index_all",
        f"citations_{recency_window}y_complete",
        f"publications_{recency_window}y_complete",
        "experience_bucket",
        "indian_origin_confidence",
        "leaderboard_score",
    ]
    leaderboard = filtered[leaderboard_columns].head(top_n).rename(
        columns={
            "name": "Name",
            "current_affiliation": "Affiliation",
            "current_country": "Country",
            "citations_all": "Citations",
            "h_index_all": "H-index",
            "i10_index_all": "i10-index",
            f"citations_{recency_window}y_complete": f"Citations ({recency_window}y)",
            f"publications_{recency_window}y_complete": f"Publications ({recency_window}y)",
            "experience_bucket": "Experience",
            "indian_origin_confidence": "Origin confidence",
            "leaderboard_score": "Score",
        }
    )
    st.dataframe(
        leaderboard,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Citations": st.column_config.NumberColumn(format="%d"),
            "H-index": st.column_config.NumberColumn(format="%d"),
            "i10-index": st.column_config.NumberColumn(format="%d"),
            f"Citations ({recency_window}y)": st.column_config.NumberColumn(format="%d"),
            f"Publications ({recency_window}y)": st.column_config.NumberColumn(format="%d"),
            "Origin confidence": st.column_config.NumberColumn(format="%d"),
            "Score": st.column_config.NumberColumn(format="%.3f"),
        },
    )

    st.subheader("Researcher Detail")
    if filtered.empty:
        st.info("No researchers match the current filters.")
        return

    selected_name = st.selectbox("Select a researcher", filtered["name"].tolist())
    selected = filtered.loc[filtered["name"] == selected_name].iloc[0]
    selected_publications = publications[publications["researcher_id"] == selected["researcher_id"]].copy()
    selected_citations = citations_by_year[
        citations_by_year["researcher_id"] == selected["researcher_id"]
    ].copy()

    metric_columns = st.columns(6)
    metric_columns[0].metric("Total citations", format_number(selected["citations_all"]))
    metric_columns[1].metric("H-index", format_number(selected["h_index_all"]))
    metric_columns[2].metric("i10-index", format_number(selected["i10_index_all"]))
    metric_columns[3].metric(
        f"Citations ({recency_window}y)",
        format_number(selected[f"citations_{recency_window}y_complete"]),
    )
    metric_columns[4].metric(
        f"Publications ({recency_window}y)",
        format_number(selected[f"publications_{recency_window}y_complete"]),
    )
    metric_columns[5].metric("Origin confidence", format_number(selected["indian_origin_confidence"]))

    left, right = st.columns([1.1, 0.9])

    with left:
        st.markdown("**Profile**")
        st.write(f"**Affiliation:** {selected['current_affiliation'] or 'NA'}")
        st.write(f"**Country:** {selected['current_country'] or 'NA'}")
        st.write(f"**AI sub-area:** {selected['ai_subarea'] or 'NA'}")
        st.write(f"**Scholar profile:** {selected['scholar_profile_url'] or 'NA'}")
        st.write(f"**Verified email domain:** {selected['verified_email_domain'] or 'NA'}")
        st.write(
            f"**Scholar recent column:** Since {int(selected['scholar_recent_since_year'])}"
            if pd.notna(selected["scholar_recent_since_year"])
            else "**Scholar recent column:** NA"
        )
        st.write(
            f"**Experience:** {format_number(selected['active_span_years'])} years "
            f"({selected['experience_bucket']})"
        )

        st.markdown("**Origin evidence**")
        st.write(selected["origin_evidence"] or "NA")
        st.write(f"**Review status:** {selected['origin_review_status'] or 'NA'}")

    with right:
        st.markdown("**Methodology flags**")
        st.write(
            "Default recency windows use complete calendar years. "
            f"As of {date.today().isoformat()}, that means 3y=`2023-2025`, 5y=`2021-2025`, 7y=`2019-2025`."
        )
        st.write(
            "Scholar's built-in recent column is preserved separately, because Google uses its own rolling window."
        )
        st.write(
            "Origin confidence should be treated as a scored evidence field, not a hard truth label."
        )

    st.markdown("**Citations per year**")
    if selected_citations.empty:
        st.info("No yearly citation rows are available.")
    else:
        selected_citations = selected_citations.sort_values("year")
        chart_data = selected_citations.set_index("year")["citations"]
        st.line_chart(chart_data, use_container_width=True)

    st.markdown("**Publication counts by year**")
    if selected_publications.empty:
        st.info("No publication rows are available.")
    else:
        pub_counts = (
            selected_publications.groupby("publication_year", dropna=True)
            .size()
            .reset_index(name="publications")
            .sort_values("publication_year")
            .set_index("publication_year")
        )
        st.bar_chart(pub_counts, use_container_width=True)

    st.markdown("**Top publications**")
    if selected_publications.empty:
        st.info("No publications were loaded for this researcher.")
    else:
        top_publications = selected_publications.sort_values(
            ["citation_count", "publication_year"], ascending=[False, False]
        ).head(15)
        st.dataframe(
            top_publications[
                ["title", "publication_year", "citation_count", "authors", "venue_text", "scholar_link"]
            ].rename(
                columns={
                    "title": "Title",
                    "publication_year": "Year",
                    "citation_count": "Citations",
                    "authors": "Authors",
                    "venue_text": "Venue",
                    "scholar_link": "Scholar link",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )


if __name__ == "__main__":
    main()
