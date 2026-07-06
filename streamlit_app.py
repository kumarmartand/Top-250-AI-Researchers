from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from config import (
    DATASET_DIR,
    CONFIDENCE_THRESHOLDS,
    DEFAULT_BENCHMARK_RANKING_WEIGHT,
    DEFAULT_MIN_ORIGIN_SCORE,
    DEFAULT_ORIGIN_COMPONENT_WEIGHTS,
    DEFAULT_RANKING_WEIGHTS,
)
from src.top250_ai.features import combine_origin_components, compute_weighted_ranking, min_max_normalize


BASE_DIR = Path(__file__).resolve().parent


@st.cache_data(show_spinner=False)
def load_datasets() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    researchers = pd.read_parquet(DATASET_DIR / "researchers_processed.parquet")
    publications = pd.read_parquet(DATASET_DIR / "publications_processed.parquet")
    yearly = pd.read_parquet(DATASET_DIR / "yearly_metrics_processed.parquet")
    return researchers, publications, yearly


def parse_json_column(value: str | None) -> dict:
    if not value:
        return {}
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {}


def safe_round(value: float | int | None, digits: int = 2) -> str:
    if value is None or pd.isna(value):
        return "NA"
    if isinstance(value, int):
        return f"{value:,}"
    return f"{value:,.{digits}f}"


def sidebar_weights() -> tuple[dict[str, float], dict[str, float], int, int]:
    st.sidebar.header("Ranking Controls")
    recency_window = st.sidebar.selectbox("Recency window", [3, 5, 7], index=1)

    st.sidebar.markdown("**Overall ranking weights**")
    ranking_weights = {}
    for key, label in [
        ("total_citations", "Total citations"),
        ("h_index", "H-index"),
        ("i10_index", "i10-index"),
        ("origin_score", "Indian-origin score"),
        ("experience_years", "Experience"),
        ("recent_citations", "Recent citations"),
        ("recent_publications", "Recent publications"),
    ]:
        ranking_weights[key] = st.sidebar.slider(
            label,
            min_value=0,
            max_value=100,
            value=int(DEFAULT_RANKING_WEIGHTS[key]),
            step=1,
        )

    with st.sidebar.expander("Tune Indian-origin sub-score", expanded=False):
        origin_weights = {}
        for key, label in [
            ("name_signal", "Name signal"),
            ("education_in_india_signal", "Education in India"),
            ("india_affiliation_signal", "India affiliation history"),
            ("india_employment_signal", "India employment history"),
            ("coauthor_india_signal", "India co-author density"),
            ("bio_keyword_signal", "Bio keyword signal"),
        ]:
            origin_weights[key] = st.slider(
                label,
                min_value=0,
                max_value=100,
                value=int(DEFAULT_ORIGIN_COMPONENT_WEIGHTS[key]),
                step=1,
            )
    benchmark_weight = st.sidebar.slider(
        "Benchmark validation",
        min_value=0,
        max_value=50,
        value=int(DEFAULT_BENCHMARK_RANKING_WEIGHT),
        step=1,
        help="Adds external validation from CSRankings, Elsevier top-2%, and Clarivate HCR when benchmark data is available.",
    )
    return ranking_weights, origin_weights, recency_window, benchmark_weight


def confidence_band_live(origin_score: float) -> str:
    if origin_score >= CONFIDENCE_THRESHOLDS["high"]:
        return "High"
    if origin_score >= CONFIDENCE_THRESHOLDS["medium"]:
        return "Medium"
    return "Low"


def recompute_origin_score(frame: pd.DataFrame, origin_weights: dict[str, float]) -> pd.Series:
    return frame.apply(
        lambda row: combine_origin_components(
            {
                "name_signal": float(row["name_signal"]),
                "education_in_india_signal": float(row["education_in_india_signal"]),
                "india_affiliation_signal": float(row["india_affiliation_signal"]),
                "india_employment_signal": float(row["india_employment_signal"]),
                "coauthor_india_signal": float(row["coauthor_india_signal"]),
                "bio_keyword_signal": float(row["bio_keyword_signal"]),
            },
            origin_weights,
        ),
        axis=1,
    )


def blend_benchmark_validation(
    frame: pd.DataFrame,
    *,
    ranking_weights: dict[str, float],
    benchmark_weight: int,
) -> pd.DataFrame:
    result = frame.copy()
    result["contribution_benchmark_validation"] = 0.0
    if benchmark_weight <= 0 or "benchmark_validation_score" not in result.columns:
        return result

    base_weight_sum = sum(max(value, 0.0) for value in ranking_weights.values()) or 1.0
    total_weight = base_weight_sum + benchmark_weight
    benchmark_component = min_max_normalize(result["benchmark_validation_score"]) * benchmark_weight / total_weight
    result["contribution_benchmark_validation"] = benchmark_component

    for column in [
        "contribution_total_citations",
        "contribution_h_index",
        "contribution_i10_index",
        "contribution_origin_score",
        "contribution_experience_years",
        "contribution_recent_citations",
        "contribution_recent_publications",
    ]:
        if column in result.columns:
            result[column] = result[column] * base_weight_sum / total_weight

    result["ranking_score"] = result["ranking_score"] * base_weight_sum / total_weight + benchmark_component * 100.0
    return result


def main() -> None:
    st.set_page_config(page_title="AI Top 250 Dashboard", layout="wide")
    st.title("Top 250 AI Researchers of Indian Origin Abroad")
    st.caption(
        "Interactive ranking over a cached OpenAlex + ORCID dataset. "
        "Indian-origin is shown as a probabilistic evidence score, not as a definitive identity label."
    )

    if not DATASET_DIR.exists():
        st.error("No processed dataset found. Run `python resolver.py`, `python fetcher.py`, and `python processor.py` first.")
        return

    researchers, publications, yearly = load_datasets()
    if researchers.empty:
        st.warning("The processed dataset is empty.")
        return

    affiliation_column = "display_affiliation" if "display_affiliation" in researchers.columns else "current_affiliation"
    country_column = "display_country" if "display_country" in researchers.columns else "current_country"

    ranking_weights, origin_weights, recency_window, benchmark_weight = sidebar_weights()

    st.sidebar.header("Filters")
    search_text = st.sidebar.text_input("Search name or affiliation")
    origin_threshold = st.sidebar.slider(
        "Minimum Indian-origin score",
        min_value=0,
        max_value=100,
        value=int(DEFAULT_MIN_ORIGIN_SCORE),
        step=1,
    )
    min_h_index = st.sidebar.slider("Minimum h-index", min_value=0, max_value=200, value=0)
    min_citations = st.sidebar.slider("Minimum citations", min_value=0, max_value=250000, value=0, step=1000)
    countries = sorted(researchers[country_column].fillna("Unknown").unique().tolist())
    selected_countries = st.sidebar.multiselect("Current country", countries, default=countries)
    buckets = sorted(researchers["experience_bucket"].fillna("Unknown").unique().tolist())
    selected_buckets = st.sidebar.multiselect("Experience bucket", buckets, default=buckets)
    confidence_bands = sorted(researchers["origin_confidence_band"].fillna("Unknown").unique().tolist())
    selected_bands = st.sidebar.multiselect("Origin confidence band", confidence_bands, default=confidence_bands)
    probable_only = st.sidebar.checkbox("Only probable Indian-origin candidates", value=True)

    live = researchers.copy()
    live["origin_score_live"] = recompute_origin_score(live, origin_weights)
    live["origin_confidence_band_live"] = live["origin_score_live"].apply(confidence_band_live)
    live = compute_weighted_ranking(
        live,
        ranking_weights=ranking_weights,
        recency_window=recency_window,
        origin_score_column="origin_score_live",
    )
    live = blend_benchmark_validation(
        live,
        ranking_weights=ranking_weights,
        benchmark_weight=benchmark_weight,
    )

    filtered = live[
        live["is_outside_india"]
        & (live[country_column].fillna("Unknown").isin(selected_countries))
        & (live["experience_bucket"].fillna("Unknown").isin(selected_buckets))
        & (live["origin_confidence_band_live"].fillna("Unknown").isin(selected_bands))
        & (live["origin_score_live"] >= origin_threshold)
        & (live["h_index"] >= min_h_index)
        & (live["total_citations"] >= min_citations)
        & (live["eligible_for_default_ranking"])
    ].copy()
    if probable_only and "probable_indian_origin" in live.columns:
        filtered = filtered[filtered["probable_indian_origin"]]

    if search_text:
        lowered = search_text.strip().lower()
        filtered = filtered[
            filtered["name"].fillna("").str.lower().str.contains(lowered)
            | filtered[affiliation_column].fillna("").str.lower().str.contains(lowered)
        ]

    filtered = filtered.sort_values("ranking_score", ascending=False).reset_index(drop=True)
    filtered["live_rank"] = filtered.index + 1
    top_250 = filtered.head(250).copy()

    st.info(
        f"Eligible candidates after filters: {len(filtered)}. "
        f"Showing the top {min(250, len(top_250))} under the current weighting."
    )
    st.caption(
        "Citations, h-index, and i10-index come from OpenAlex. "
        "The India-origin score is recomputed live from its components using the sliders. "
        "When benchmark columns are available, the final score can also incorporate external validation from CSRankings, Elsevier, and Clarivate."
    )

    leaderboard_columns = [
        "live_rank",
        "name",
        affiliation_column,
        country_column,
        "total_citations",
        "h_index",
        "i10_index",
        "matched_query_count",
        "origin_score_live",
        "origin_confidence_band_live",
        "experience_years",
        "experience_bucket",
        f"recent_citation_sum_{recency_window}y",
        f"recent_pub_count_{recency_window}y",
        "recent_activity_ratio",
        "ranking_score",
    ]
    if "benchmark_validation_score" in top_250.columns:
        leaderboard_columns.extend(["benchmark_validation_score", "benchmark_source_count"])
    st.subheader("Leaderboard")
    st.dataframe(
        top_250[leaderboard_columns].rename(
            columns={
                "live_rank": "Rank",
                "name": "Name",
                affiliation_column: "Affiliation",
                country_column: "Country",
                "total_citations": "Citations",
                "h_index": "H-index",
                "i10_index": "i10-index",
                "matched_query_count": "Name query hits",
                "origin_score_live": "Indian-origin score",
                "origin_confidence_band_live": "Confidence",
                "experience_years": "Experience years",
                "experience_bucket": "Experience bucket",
                f"recent_citation_sum_{recency_window}y": f"Recent citations ({recency_window}y)",
                f"recent_pub_count_{recency_window}y": f"Recent publications ({recency_window}y)",
                "recent_activity_ratio": "Recent activity ratio",
                "benchmark_validation_score": "Benchmark score",
                "benchmark_source_count": "Benchmark sources",
                "ranking_score": "Score",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )

    csv_data = top_250.to_csv(index=False).encode("utf-8")
    st.download_button("Download current Top 250 as CSV", csv_data, file_name="top_250_ai_researchers.csv", mime="text/csv")

    scatter_frame = top_250[["name", affiliation_column, "total_citations", "h_index", "i10_index", "origin_score_live", "ranking_score", "experience_years", "experience_bucket"]].dropna(
        subset=["experience_years", "h_index"]
    )
    bucket_frame = top_250[["experience_bucket"]].dropna()
    activity_frame = top_250[["recent_activity_ratio"]].dropna()

    chart_left, chart_right = st.columns(2)
    with chart_left:
        if scatter_frame.empty:
            st.info("No scatter-plot data is available for the current filter state.")
        else:
            scatter = (
                alt.Chart(scatter_frame)
                .mark_circle(size=70)
                .encode(
                    x=alt.X("experience_years:Q", title="Experience years"),
                    y=alt.Y("h_index:Q", title="H-index"),
                    color=alt.Color("experience_bucket:N", title="Experience bucket"),
                    tooltip=[
                        "name",
                        affiliation_column,
                        "total_citations",
                        "h_index",
                        "i10_index",
                        "origin_score_live",
                        "ranking_score",
                    ],
                )
                .properties(title="H-index vs experience")
            )
            st.altair_chart(scatter, use_container_width=True)

    with chart_right:
        if bucket_frame.empty:
            st.info("No experience-bucket data is available for the current filter state.")
        else:
            hist = (
                alt.Chart(bucket_frame)
                .mark_bar()
                .encode(
                    x=alt.X("experience_bucket:N", title="Experience bucket"),
                    y=alt.Y("count():Q", title="Researchers"),
                    color=alt.Color("experience_bucket:N", legend=None),
                    tooltip=["experience_bucket", "count():Q"],
                )
                .properties(title="Experience bucket distribution")
            )
            st.altair_chart(hist, use_container_width=True)

    if activity_frame.empty:
        st.info("No recent-activity data is available for the current filter state.")
    else:
        activity_chart = (
            alt.Chart(activity_frame)
            .mark_bar()
            .encode(
                x=alt.X("recent_activity_ratio:Q", bin=alt.Bin(maxbins=25), title="Recent activity ratio"),
                y=alt.Y("count():Q", title="Researchers"),
                tooltip=["count():Q"],
            )
            .properties(title="Recent activity ratio distribution")
        )
        st.altair_chart(activity_chart, use_container_width=True)

    st.subheader("Researcher Detail")
    if top_250.empty:
        st.warning("No researchers match the current filter settings.")
        return

    selected_name = st.selectbox("Select a researcher", top_250["name"].tolist())
    selected = top_250[top_250["name"] == selected_name].iloc[0]
    selected_publications = publications[publications["openalex_id"] == selected["openalex_id"]].copy()
    selected_yearly = yearly[yearly["openalex_id"] == selected["openalex_id"]].copy()
    evidence = parse_json_column(selected["origin_evidence_json"])

    metric_cols = st.columns(7)
    metric_cols[0].metric("Rank", safe_round(selected["live_rank"], 0))
    metric_cols[1].metric("Citations", safe_round(selected["total_citations"], 0))
    metric_cols[2].metric("H-index", safe_round(selected["h_index"], 0))
    metric_cols[3].metric("i10-index", safe_round(selected["i10_index"], 0))
    metric_cols[4].metric("Indian-origin score", safe_round(selected["origin_score_live"]))
    metric_cols[5].metric("Benchmark score", safe_round(selected.get("benchmark_validation_score")))
    metric_cols[6].metric("Final score", safe_round(selected["ranking_score"]))

    tab1, tab2, tab3 = st.tabs(["Score Proof", "Origin Evidence", "Publications & Timeline"])

    with tab1:
        st.markdown("**Why this researcher is ranked here**")
        contributions = pd.DataFrame(
            {
                "Component": [
                    "Total citations",
                    "H-index",
                    "i10-index",
                    "Indian-origin score",
                    "Experience",
                    "Recent citations",
                    "Recent publications",
                    "Benchmark validation",
                ],
                "Weight": [
                    ranking_weights["total_citations"],
                    ranking_weights["h_index"],
                    ranking_weights["i10_index"],
                    ranking_weights["origin_score"],
                    ranking_weights["experience_years"],
                    ranking_weights["recent_citations"],
                    ranking_weights["recent_publications"],
                    benchmark_weight,
                ],
                "Contribution": [
                    selected["contribution_total_citations"] * 100.0,
                    selected["contribution_h_index"] * 100.0,
                    selected["contribution_i10_index"] * 100.0,
                    selected["contribution_origin_score"] * 100.0,
                    selected["contribution_experience_years"] * 100.0,
                    selected["contribution_recent_citations"] * 100.0,
                    selected["contribution_recent_publications"] * 100.0,
                    selected.get("contribution_benchmark_validation", 0.0) * 100.0,
                ],
            }
        )
        contributions = contributions.dropna(subset=["Contribution"])
        st.dataframe(contributions, use_container_width=True, hide_index=True)
        if contributions.empty:
            st.info("No score-contribution data is available for this researcher.")
        else:
            contribution_chart = (
                alt.Chart(contributions)
                .mark_bar()
                .encode(
                    x=alt.X("Contribution:Q", title="Contribution to final score"),
                    y=alt.Y("Component:N", sort="-x"),
                    color=alt.Color("Component:N", legend=None),
                    tooltip=["Component", "Weight", "Contribution"],
                )
            )
            st.altair_chart(contribution_chart, use_container_width=True)

        if selected.get("benchmark_evidence_json"):
            st.markdown("**External benchmark evidence**")
            st.json(parse_json_column(selected["benchmark_evidence_json"]))

    with tab2:
        st.warning(
            "This is a probabilistic estimate from name, affiliation, ORCID, and co-author signals. "
            "It is not a confirmed statement of identity or nationality."
        )
        origin_rows = pd.DataFrame(
            [
                {"Component": "Name signal", "Raw score": selected["name_signal"], "Weight": origin_weights["name_signal"]},
                {"Component": "Education in India", "Raw score": selected["education_in_india_signal"], "Weight": origin_weights["education_in_india_signal"]},
                {"Component": "India affiliation history", "Raw score": selected["india_affiliation_signal"], "Weight": origin_weights["india_affiliation_signal"]},
                {"Component": "India employment history", "Raw score": selected["india_employment_signal"], "Weight": origin_weights["india_employment_signal"]},
                {"Component": "India co-author density", "Raw score": selected["coauthor_india_signal"], "Weight": origin_weights["coauthor_india_signal"]},
                {"Component": "Bio keyword signal", "Raw score": selected["bio_keyword_signal"], "Weight": origin_weights["bio_keyword_signal"]},
            ]
        )
        st.dataframe(origin_rows, use_container_width=True, hide_index=True)
        st.markdown("**Evidence**")
        st.json(evidence)
        st.write(f"**Name query hits:** {int(selected.get('matched_query_count', 0))}")
        st.write(f"**Affiliation history countries:** {selected['affiliation_country_history'] or 'NA'}")

    with tab3:
        if selected_yearly.empty:
            st.info("No yearly metrics are available.")
        else:
            yearly_long = selected_yearly.dropna(subset=["year", "works_count", "cited_by_count"]).sort_values("year")
            if yearly_long.empty:
                st.info("No yearly metrics are available.")
            else:
                citation_chart = (
                    alt.Chart(yearly_long)
                    .mark_line(point=True)
                    .encode(
                        x=alt.X("year:Q", title="Year"),
                        y=alt.Y("cited_by_count:Q", title="Citations received"),
                        tooltip=["year", "cited_by_count", "works_count"],
                    )
                    .properties(title="Citations received by year")
                )
                publication_chart = (
                    alt.Chart(yearly_long)
                    .mark_bar()
                    .encode(
                        x=alt.X("year:Q", title="Year"),
                        y=alt.Y("works_count:Q", title="Publications"),
                        tooltip=["year", "works_count", "cited_by_count"],
                    )
                    .properties(title="Publications by year")
                )
                st.altair_chart(citation_chart, use_container_width=True)
                st.altair_chart(publication_chart, use_container_width=True)

        if selected_publications.empty:
            st.info("No publication detail rows are available.")
        else:
            st.dataframe(
                selected_publications.sort_values("cited_by_count", ascending=False)[
                    ["title", "publication_year", "cited_by_count", "source", "work_type"]
                ].rename(
                    columns={
                        "title": "Title",
                        "publication_year": "Year",
                        "cited_by_count": "Citations",
                        "source": "Venue",
                        "work_type": "Type",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )


if __name__ == "__main__":
    main()
