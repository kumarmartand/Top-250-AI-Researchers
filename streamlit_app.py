from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import config as cfg
from src.top250_ai.features import combine_origin_components, compute_weighted_ranking, min_max_normalize


BASE_DIR = Path(__file__).resolve().parent
CONFIDENCE_THRESHOLDS = cfg.CONFIDENCE_THRESHOLDS
DATASET_DIR = cfg.DATASET_DIR
DEFAULT_BENCHMARK_RANKING_WEIGHT = cfg.DEFAULT_BENCHMARK_RANKING_WEIGHT
DEFAULT_MIN_ORIGIN_SCORE = cfg.DEFAULT_MIN_ORIGIN_SCORE
DEFAULT_ORIGIN_COMPONENT_WEIGHTS = cfg.DEFAULT_ORIGIN_COMPONENT_WEIGHTS
DEFAULT_RANKING_WEIGHTS = cfg.DEFAULT_RANKING_WEIGHTS
RANKING_COMPONENT_LABELS = getattr(
    cfg,
    "RANKING_COMPONENT_LABELS",
    {
        "total_citations": "Total citations",
        "h_index": "H-index",
        "i10_index": "i10-index",
        "origin_score": "Indian-origin score",
        "experience_years": "Experience",
        "recent_citations": "Recent citations",
        "recent_publications": "Recent publications",
        "trajectory_score": "Trajectory",
        "awards_score": "Awards",
        "fellowships_score": "Fellowships",
    },
)
RANKING_COMPONENT_DESCRIPTIONS = getattr(
    cfg,
    "RANKING_COMPONENT_DESCRIPTIONS",
    {key: label for key, label in RANKING_COMPONENT_LABELS.items()},
)
ORIGIN_COMPONENT_LABELS = getattr(
    cfg,
    "ORIGIN_COMPONENT_LABELS",
    {
        "name_signal": "Name signal",
        "education_in_india_signal": "Education in India",
        "india_affiliation_signal": "India affiliation history",
        "india_employment_signal": "India employment history",
        "coauthor_india_signal": "India co-author density",
        "bio_keyword_signal": "Bio keyword signal",
    },
)
RANKING_COMPONENT_ORDER = list(RANKING_COMPONENT_LABELS.keys())
ORIGIN_COMPONENT_ORDER = list(ORIGIN_COMPONENT_LABELS.keys())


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


def confidence_band_live(origin_score: float) -> str:
    if origin_score >= CONFIDENCE_THRESHOLDS["high"]:
        return "High"
    if origin_score >= CONFIDENCE_THRESHOLDS["medium"]:
        return "Medium"
    return "Low"


def sidebar_weights() -> tuple[dict[str, float], dict[str, float], int, int]:
    st.sidebar.header("Ranking Controls")
    recency_window = st.sidebar.selectbox("Recency window", [3, 5, 7], index=1)

    st.sidebar.markdown("**Overall ranking weights**")
    ranking_weights: dict[str, float] = {}
    for key in RANKING_COMPONENT_ORDER:
        ranking_weights[key] = st.sidebar.slider(
            RANKING_COMPONENT_LABELS[key],
            min_value=0,
            max_value=100,
            value=int(DEFAULT_RANKING_WEIGHTS[key]),
            step=1,
            help=RANKING_COMPONENT_DESCRIPTIONS[key],
        )

    with st.sidebar.expander("Tune Indian-origin sub-score", expanded=False):
        origin_weights: dict[str, float] = {}
        for key in ORIGIN_COMPONENT_ORDER:
            origin_weights[key] = st.slider(
                ORIGIN_COMPONENT_LABELS[key],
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
        help="Adds external validation from CSRankings, Elsevier top-2%, and Clarivate when benchmark data is available.",
    )
    return ranking_weights, origin_weights, recency_window, benchmark_weight


def recompute_origin_score(frame: pd.DataFrame, origin_weights: dict[str, float]) -> pd.Series:
    return frame.apply(
        lambda row: combine_origin_components(
            {key: float(row[key]) for key in ORIGIN_COMPONENT_ORDER},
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

    contribution_columns = [
        column
        for column in result.columns
        if column.startswith("contribution_") and column != "contribution_benchmark_validation"
    ]
    for column in contribution_columns:
        result[column] = result[column] * base_weight_sum / total_weight

    result["ranking_score"] = result["ranking_score"] * base_weight_sum / total_weight + benchmark_component * 100.0
    return result


def build_factor_frame(ranking_weights: dict[str, float]) -> pd.DataFrame:
    rows = []
    for key in RANKING_COMPONENT_ORDER:
        rows.append(
            {
                "Factor": RANKING_COMPONENT_LABELS[key],
                "Current weight": ranking_weights[key],
                "What it means": RANKING_COMPONENT_DESCRIPTIONS[key],
            }
        )
    return pd.DataFrame(rows)


def build_score_proof_frame(selected: pd.Series, ranking_weights: dict[str, float], benchmark_weight: int) -> pd.DataFrame:
    rows = []
    for key in RANKING_COMPONENT_ORDER:
        contribution_column = f"contribution_{key}"
        rows.append(
            {
                "Component": RANKING_COMPONENT_LABELS[key],
                "Weight": ranking_weights[key],
                "Contribution": float(selected.get(contribution_column, 0.0) or 0.0) * 100.0,
            }
        )
    rows.append(
        {
            "Component": "Benchmark validation",
            "Weight": benchmark_weight,
            "Contribution": float(selected.get("contribution_benchmark_validation", 0.0) or 0.0) * 100.0,
        }
    )
    return pd.DataFrame(rows)


def build_origin_rows(selected: pd.Series, origin_weights: dict[str, float]) -> pd.DataFrame:
    rows = []
    for key in ORIGIN_COMPONENT_ORDER:
        rows.append(
            {
                "Component": ORIGIN_COMPONENT_LABELS[key],
                "Raw score": float(selected[key]),
                "Weight": origin_weights[key],
            }
        )
    return pd.DataFrame(rows)


def top250_filter_frame(
    researchers: pd.DataFrame,
    *,
    affiliation_column: str,
    country_column: str,
    ranking_weights: dict[str, float],
    origin_weights: dict[str, float],
    recency_window: int,
    benchmark_weight: int,
) -> tuple[pd.DataFrame, dict[str, object]]:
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
    min_recent_activity = st.sidebar.slider(
        "Minimum recent activity ratio",
        min_value=0.0,
        max_value=1.0,
        value=0.0,
        step=0.05,
    )
    min_recent_citations = st.sidebar.slider(
        f"Minimum recent citations ({recency_window}y)",
        min_value=0,
        max_value=int(researchers[f"recent_citation_sum_{recency_window}y"].max() or 0),
        value=0,
        step=100,
    )
    min_recent_publications = st.sidebar.slider(
        f"Minimum recent publications ({recency_window}y)",
        min_value=0,
        max_value=int(researchers[f"recent_pub_count_{recency_window}y"].max() or 0),
        value=0,
        step=1,
    )
    min_award_count = st.sidebar.slider("Minimum award count", min_value=0, max_value=10, value=0, step=1)
    min_fellowship_count = st.sidebar.slider("Minimum fellowship count", min_value=0, max_value=10, value=0, step=1)

    countries = sorted(researchers[country_column].fillna("Unknown").unique().tolist())
    selected_countries = st.sidebar.multiselect("Current country", countries, default=countries)
    buckets = sorted(researchers["experience_bucket"].fillna("Unknown").unique().tolist())
    selected_buckets = st.sidebar.multiselect("Experience bucket", buckets, default=buckets)
    confidence_bands = sorted(researchers["origin_confidence_band"].fillna("Unknown").unique().tolist())
    selected_bands = st.sidebar.multiselect("Origin confidence band", confidence_bands, default=confidence_bands)
    trajectory_bands = sorted(researchers["trajectory_band"].fillna("Unknown").unique().tolist())
    selected_trajectory_bands = st.sidebar.multiselect("Trajectory band", trajectory_bands, default=trajectory_bands)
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
        & live["eligible_for_default_ranking"]
        & (live[country_column].fillna("Unknown").isin(selected_countries))
        & (live["experience_bucket"].fillna("Unknown").isin(selected_buckets))
        & (live["origin_confidence_band_live"].fillna("Unknown").isin(selected_bands))
        & (live["trajectory_band"].fillna("Unknown").isin(selected_trajectory_bands))
        & (live["origin_score_live"] >= origin_threshold)
        & (live["h_index"] >= min_h_index)
        & (live["total_citations"] >= min_citations)
        & (live["recent_activity_ratio"] >= min_recent_activity)
        & (live[f"recent_citation_sum_{recency_window}y"] >= min_recent_citations)
        & (live[f"recent_pub_count_{recency_window}y"] >= min_recent_publications)
        & (live["award_count"].fillna(0) >= min_award_count)
        & (live["fellowship_count"].fillna(0) >= min_fellowship_count)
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
    return filtered, {
        "search_text": search_text,
        "origin_threshold": origin_threshold,
        "min_h_index": min_h_index,
        "min_citations": min_citations,
        "min_recent_activity": min_recent_activity,
        "min_recent_citations": min_recent_citations,
        "min_recent_publications": min_recent_publications,
        "min_award_count": min_award_count,
        "min_fellowship_count": min_fellowship_count,
        "selected_countries": selected_countries,
    }


def main() -> None:
    st.set_page_config(page_title="AI Top 250 Dashboard", layout="wide")
    st.title("Top 250 AI Researchers of Indian Origin Abroad")
    st.caption(
        "Interactive ranking over a cached OpenAlex + ORCID dataset. "
        "Indian-origin is a probabilistic evidence score, and awards/fellowships depend on what is publicly exposed in ORCID."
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

    with st.expander("Actual factors considered", expanded=False):
        st.dataframe(build_factor_frame(ranking_weights), width="stretch", hide_index=True)
        st.caption(
            "Trajectory is computed from recent-vs-prior 3-year momentum. "
            "Awards and fellowships only count when public ORCID distinctions, memberships, or biography text expose them."
        )

    filtered, _ = top250_filter_frame(
        researchers,
        affiliation_column=affiliation_column,
        country_column=country_column,
        ranking_weights=ranking_weights,
        origin_weights=origin_weights,
        recency_window=recency_window,
        benchmark_weight=benchmark_weight,
    )
    top_250 = filtered.head(250).copy()

    st.info(
        f"Eligible candidates after filters: {len(filtered)}. "
        f"Showing the top {min(250, len(top_250))} under the current weighting."
    )
    st.caption(
        "Citations, h-index, and i10-index come from OpenAlex. "
        "Recency and trajectory use OpenAlex yearly counts. "
        "Awards/fellowships come from public ORCID evidence when available. "
        "Benchmark validation can add CSRankings, Elsevier top-2%, and Clarivate HCR support."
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
        "trajectory_score",
        "trajectory_band",
        "award_count",
        "fellowship_count",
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
                "trajectory_score": "Trajectory score",
                "trajectory_band": "Trajectory band",
                "award_count": "Awards found",
                "fellowship_count": "Fellowships found",
                "benchmark_validation_score": "Benchmark score",
                "benchmark_source_count": "Benchmark sources",
                "ranking_score": "Score",
            }
        ),
        width="stretch",
        hide_index=True,
    )

    csv_data = top_250.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download current Top 250 as CSV",
        csv_data,
        file_name="top_250_ai_researchers.csv",
        mime="text/csv",
    )

    scatter_frame = top_250[
        [
            "name",
            affiliation_column,
            "total_citations",
            "h_index",
            "i10_index",
            "origin_score_live",
            "ranking_score",
            "experience_years",
            "experience_bucket",
            "trajectory_band",
            "trajectory_score",
            "recent_activity_ratio",
        ]
    ].dropna(subset=["experience_years", "h_index"])
    bucket_frame = top_250[["experience_bucket"]].dropna()
    activity_frame = top_250[["trajectory_score", "recent_activity_ratio", "trajectory_band"]].dropna()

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
                    color=alt.Color("trajectory_band:N", title="Trajectory band"),
                    tooltip=[
                        "name",
                        affiliation_column,
                        "total_citations",
                        "h_index",
                        "i10_index",
                        "origin_score_live",
                        "trajectory_score",
                        "ranking_score",
                    ],
                )
                .properties(title="H-index vs experience")
            )
            st.altair_chart(scatter, width="stretch")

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
            st.altair_chart(hist, width="stretch")

    if activity_frame.empty:
        st.info("No recency / trajectory data is available for the current filter state.")
    else:
        activity_chart = (
            alt.Chart(activity_frame)
            .mark_circle(size=70)
            .encode(
                x=alt.X("recent_activity_ratio:Q", title="Recent activity ratio"),
                y=alt.Y("trajectory_score:Q", title="Trajectory score"),
                color=alt.Color("trajectory_band:N", title="Trajectory band"),
                tooltip=["trajectory_score", "recent_activity_ratio", "trajectory_band"],
            )
            .properties(title="Trajectory vs recent activity")
        )
        st.altair_chart(activity_chart, width="stretch")

    st.subheader("Researcher Detail")
    if top_250.empty:
        st.warning("No researchers match the current filter settings.")
        return

    selector_frame = top_250[[affiliation_column, "name"]].fillna("NA")
    selector_frame["selector_label"] = selector_frame.apply(
        lambda row: f"{row['name']} | {row[affiliation_column]}",
        axis=1,
    )
    selected_label = st.selectbox("Select a researcher", selector_frame["selector_label"].tolist())
    selected = top_250.loc[selector_frame["selector_label"] == selected_label].iloc[0]
    selected_publications = publications[publications["openalex_id"] == selected["openalex_id"]].copy()
    selected_yearly = yearly[yearly["openalex_id"] == selected["openalex_id"]].copy()
    origin_evidence = parse_json_column(selected["origin_evidence_json"])
    honors_evidence = parse_json_column(selected.get("honors_evidence_json"))

    metric_cols = st.columns(8)
    metric_cols[0].metric("Rank", safe_round(int(selected["live_rank"]), 0))
    metric_cols[1].metric("Citations", safe_round(selected["total_citations"], 0))
    metric_cols[2].metric("H-index", safe_round(selected["h_index"], 0))
    metric_cols[3].metric("i10-index", safe_round(selected["i10_index"], 0))
    metric_cols[4].metric("Indian-origin score", safe_round(selected["origin_score_live"]))
    metric_cols[5].metric("Trajectory", safe_round(selected["trajectory_score"]))
    metric_cols[6].metric("Awards / Fellowships", f"{int(selected.get('award_count', 0))} / {int(selected.get('fellowship_count', 0))}")
    metric_cols[7].metric("Final score", safe_round(selected["ranking_score"]))

    tab1, tab2, tab3, tab4 = st.tabs(
        ["Score Proof", "Origin Evidence", "Recency & Trajectory", "Honors & Publications"]
    )

    with tab1:
        st.markdown("**Why this researcher is ranked here**")
        contributions = build_score_proof_frame(selected, ranking_weights, benchmark_weight)
        contributions = contributions[contributions["Weight"] > 0]
        st.dataframe(contributions, width="stretch", hide_index=True)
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
            st.altair_chart(contribution_chart, width="stretch")

        if selected.get("benchmark_evidence_json"):
            st.markdown("**External benchmark evidence**")
            st.json(parse_json_column(selected["benchmark_evidence_json"]))

    with tab2:
        st.warning(
            "This is a probabilistic estimate from name, affiliation, ORCID, and co-author signals. "
            "It is not a confirmed statement of identity or nationality."
        )
        st.dataframe(build_origin_rows(selected, origin_weights), width="stretch", hide_index=True)
        st.markdown("**Evidence**")
        st.json(origin_evidence)
        st.write(f"**Name query hits:** {int(selected.get('matched_query_count', 0))}")
        st.write(f"**Affiliation history countries:** {selected['affiliation_country_history'] or 'NA'}")

    with tab3:
        recency_rows = pd.DataFrame(
            [
                {
                    "Window": "3 years",
                    "Recent publications": int(selected.get("recent_pub_count_3y", 0)),
                    "Recent citations": int(selected.get("recent_citation_sum_3y", 0)),
                },
                {
                    "Window": "5 years",
                    "Recent publications": int(selected.get("recent_pub_count_5y", 0)),
                    "Recent citations": int(selected.get("recent_citation_sum_5y", 0)),
                },
                {
                    "Window": "7 years",
                    "Recent publications": int(selected.get("recent_pub_count_7y", 0)),
                    "Recent citations": int(selected.get("recent_citation_sum_7y", 0)),
                },
            ]
        )
        trajectory_rows = pd.DataFrame(
            [
                {"Metric": "First publication year", "Value": selected.get("first_pub_year")},
                {"Metric": "Latest publication year", "Value": selected.get("latest_pub_year")},
                {"Metric": "Previous publications (prior 3y)", "Value": int(selected.get("previous_pub_count_3y", 0))},
                {"Metric": "Previous citations (prior 3y)", "Value": int(selected.get("previous_citation_sum_3y", 0))},
                {"Metric": "Publication momentum (3y)", "Value": float(selected.get("publication_momentum_3y", 0.0))},
                {"Metric": "Citation momentum (3y)", "Value": float(selected.get("citation_momentum_3y", 0.0))},
                {"Metric": "Recent activity ratio", "Value": float(selected.get("recent_activity_ratio", 0.0))},
                {"Metric": "Trajectory band", "Value": selected.get("trajectory_band")},
            ]
        )
        trajectory_rows["Value"] = trajectory_rows["Value"].map(
            lambda value: str(value) if isinstance(value, str) else safe_round(value)
        )
        left, right = st.columns(2)
        with left:
            st.markdown("**Recency windows**")
            st.dataframe(recency_rows, width="stretch", hide_index=True)
        with right:
            st.markdown("**Trajectory details**")
            st.dataframe(trajectory_rows, width="stretch", hide_index=True)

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
                st.altair_chart(citation_chart, width="stretch")
                st.altair_chart(publication_chart, width="stretch")

    with tab4:
        honors_rows = pd.DataFrame(
            [
                {"Metric": "Awards score", "Value": float(selected.get("awards_score", 0.0))},
                {"Metric": "Fellowships score", "Value": float(selected.get("fellowships_score", 0.0))},
                {"Metric": "Awards found", "Value": int(selected.get("award_count", 0))},
                {"Metric": "Fellowships found", "Value": int(selected.get("fellowship_count", 0))},
            ]
        )
        st.markdown("**Awards and fellowships evidence**")
        st.dataframe(honors_rows, width="stretch", hide_index=True)
        if honors_evidence:
            st.json(honors_evidence)
        else:
            st.info("No public ORCID awards or fellowship evidence was found for this researcher in the current refresh.")

        if selected_publications.empty:
            st.info("No publication detail rows are available.")
        else:
            st.markdown("**Top publications**")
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
                width="stretch",
                hide_index=True,
            )


if __name__ == "__main__":
    main()
