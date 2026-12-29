"""
TidyTuesday central menu app.

Run with:
    streamlit run app.py
    (or double-click launch.bat)

Features:
  - Ingest: download a week's dataset from GitHub into data/<year>/<week>/
  - Explore: work with local copies only (fully offline once ingested)
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import tidy


def _reload_core_modules():
    """Streamlit reruns the script but does NOT reload imported modules, so
    edits to core/ would be invisible until a full app restart. Reload any
    core module whose source file changed since it was first imported."""
    import importlib

    for name in ["core.tidy", "core.projects.oa_pricing"]:
        mod = sys.modules.get(name)
        if mod is None:
            continue
        try:
            src = Path(mod.__file__)
            if not hasattr(mod, "_loaded_mtime"):
                mod._loaded_mtime = src.stat().st_mtime if src.exists() else 0
                continue
            if src.exists() and src.stat().st_mtime > mod._loaded_mtime:
                importlib.reload(mod)
                mod._loaded_mtime = src.stat().st_mtime
        except Exception:
            pass


_reload_core_modules()

st.set_page_config(page_title="TidyTuesday Lab", page_icon="🗓️", layout="wide")

# ---------------------------------------------------------------- sidebar

st.sidebar.title("🗓️ TidyTuesday Lab")

# navigation shortcuts from page content (e.g. Home -> Projects buttons)
if "nav_page" in st.session_state:
    st.session_state["_nav_radio"] = st.session_state.pop("nav_page")

page = st.sidebar.radio(
    "Go to",
    ["🏠 Home", "⬇️ Ingest a week", "🔍 Data explorer", "📊 Projects"],
    label_visibility="collapsed",
    key="_nav_radio",
)

weeks = tidy.list_ingested_weeks()
if weeks:
    st.sidebar.divider()
    st.sidebar.caption("Ingested weeks (newest first)")
    for w in weeks:
        st.sidebar.markdown(f"- `{w}`")
else:
    st.sidebar.info("No weeks ingested yet.")

# ---------------------------------------------------------------- pages

if page == "🏠 Home":
    st.title("🗓️ TidyTuesday Lab")
    st.markdown(
        """
        A local-first playground for the weekly [TidyTuesday](https://github.com/rfordatascience/tidytuesday)
        datasets.

        **How it works**
        1. **Ingest** a week's dataset once (requires internet) — files are saved under
           `tidy_tuesday/data/<year>/<week>/`.
        2. **Explore** from those local copies afterwards — the explorer never touches
           the network, so you can work fully offline.
        3. Each week keeps its own subfolder, so nothing collides across weeks.
        """
    )

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Recently ingested")
        if weeks:
            for w in weeks[:10]:
                st.markdown(f"`{w}` — {tidy.describe_week(w).split(': ', 1)[1]}")
        else:
            st.info("Nothing yet. Head to **Ingest a week** to get started.")
    with col2:
        st.subheader("Projects")
        st.markdown(
            "📊 **Open-Access Pricing** — journal APCs, 2026-12-29 dataset"
        )
        if st.button("Open Open-Access Pricing →"):
            st.session_state["nav_page"] = "📊 Projects"
            st.rerun()
        st.divider()
        st.subheader("Suggested next dataset")
        recent = tidy.most_recent_tuesday()
        st.markdown(
            f"The most recent Tuesday is **{recent.isoformat()}**.\n\n"
            f"Use the date picker on the *Ingest a week* page — it defaults to this."
        )
        if st.button("Start ingesting this week →"):
            st.session_state["ingest_date"] = recent.isoformat()
            st.rerun()

elif page == "⬇️ Ingest a week":
    st.title("⬇️ Ingest a week")
    st.caption("Downloads the dataset files from GitHub into a local subfolder. Requires internet — once per week.")

    default = st.session_state.pop("ingest_date", tidy.most_recent_tuesday().isoformat())
    week = st.text_input(
        "Week date (YYYY-MM-DD, must be a Tuesday)",
        value=default,
        help="TidyTuesday datasets are named by the Tuesday they were published.",
    )

    col_a, col_b = st.columns([1, 3])
    with col_a:
        do_ingest = st.button("📥 Download this week", type="primary")
    with col_b:
        force = st.checkbox("Re-download even if files exist", value=False)

    st.divider()
    st.subheader("Optional: attach a data dictionary")
    st.caption(
        "Different weeks have different schemas, so dictionaries are optional and per-week. "
        "Paste the *variable,class,description* table from the dataset's GitHub page "
        "(you can paste all files' dictionaries at once, separated by blank lines or headers)."
    )
    dict_text = st.text_area(
        "Data dictionary CSV",
        height=120,
        placeholder="variable,class,description\nsource_id,double,Internal journal identifier.\n...",
        key="ingest_dict",
    )

    if do_ingest:
        if not tidy.is_valid_date(week):
            st.error(f"`{week}` is not a valid YYYY-MM-DD Tuesday date. Try something like `2026-12-29`.")
        else:
            try:
                with st.spinner(f"Downloading {week} ..."):
                    saved = tidy.download_week(week, force=force)
                st.success(f"Saved {len(saved)} file(s) to `{tidy.week_dir(week)}`")
                for name in saved:
                    st.markdown(f"- `{name}`")
                st.info("You can now explore this week fully offline via **Data explorer**.")
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

    if st.button("📖 Save data dictionary for this week", disabled=not tidy.is_valid_date(week or "")):
        if not tidy.is_valid_date(week):
            st.error(f"`{week}` is not a valid YYYY-MM-DD Tuesday date.")
        elif not dict_text.strip():
            st.warning("Paste the dictionary CSV text first.")
        else:
            try:
                stem, n = tidy.save_dictionary(week, dict_text)
                st.success(f"Saved dictionary for `{stem}` ({n} variables) to the week folder.")
            except ValueError as exc:
                st.error(str(exc))

    # Already-on-disk shortcut
    if weeks:
        st.divider()
        st.subheader("Or jump to an ingested week")
        pick = st.selectbox("Week", weeks, key="ingest_pick")
        if st.button("Open in explorer →"):
            st.session_state["explorer_week"] = pick
            st.rerun()

elif page == "🔍 Data explorer":
    st.title("🔍 Data explorer")
    st.caption("Loads from local copies only — works offline.")

    if not weeks:
        st.warning("No weeks ingested yet. Use **Ingest a week** first.")
        st.stop()

    c1, c2 = st.columns(2)
    with c1:
        week = st.selectbox(
            "Week",
            weeks,
            index=weeks.index(st.session_state.get("explorer_week"))
            if st.session_state.get("explorer_week") in weeks else 0,
        )
    files = tidy.local_files(week)
    with c2:
        fname = st.selectbox("File", [p.name for p in files]) if files else None

    if not fname:
        st.info("This week has no local data files yet.")
        st.stop()

    path = tidy.week_dir(week) / fname
    try:
        df = tidy.load_frame(week, fname)
    except Exception as exc:
        st.error(f"Could not read `{fname}`: {exc}")
        st.stop()

    st.subheader(tidy.describe_week(week))
    st.caption(f"File: `{path}` ({path.stat().st_size / 1024:.1f} KB)")

    dictionary = tidy.load_dictionary(week, fname)
    if dictionary is not None:
        with st.expander("📖 Data dictionary", expanded=False):
            st.dataframe(dictionary, hide_index=True)
            # Flag dictionary columns that don't appear in the actual data
            dict_vars = {str(v).strip() for v in dictionary["variable"]}
            missing = dict_vars - set(df.columns)
            extra = set(df.columns) - dict_vars
            if missing:
                st.warning(f"In dictionary but not in data: {sorted(missing)}")
            if extra:
                st.info(f"In data but not in dictionary: {sorted(extra)}")

    # ---- summary
    stats = tidy.df_summary(df)
    m = st.columns(6)
    for col, (label, val) in zip(
        m,
        [
            ("Rows", f"{stats['rows']:,}"),
            ("Columns", stats["columns"]),
            ("Numeric", stats["numeric_cols"]),
            ("Text", stats["object_cols"]),
            ("Nulls", f"{stats['null_cells']:,}"),
            ("Memory", f"{stats['memory_mb']} MB"),
        ],
    ):
        col.metric(label, val)

    # ---- raw view
    view = st.radio("View", ["Head", "Tail", "Describe", "Info"], horizontal=True)
    if view == "Head":
        st.dataframe(df.head(100))
    elif view == "Tail":
        st.dataframe(df.tail(100))
    elif view == "Describe":
        st.dataframe(df.describe(include="all").T)
    else:
        buf = pd.DataFrame({"column": df.columns, "dtype": df.dtypes.astype(str), "nulls": df.isna().sum().values})
        st.dataframe(buf)

    # ---- filter
    st.divider()
    st.subheader("Explore / filter")
    f1, f2 = st.columns(2)
    with f1:
        filter_col = st.selectbox("Column", ["(none)"] + list(df.columns))
    with f2:
        filter_op = st.selectbox("Op", ["(none)", "==", "!=", ">", "<", ">=", "<=", "contains"]) if filter_col != "(none)" else "(none)"

    filtered = df
    if filter_col != "(none)" and filter_op != "(none)":
        series = df[filter_col]
        raw = st.text_input(f"Value for `{filter_col}`")
        if raw:
            try:
                if filter_op in (">", "<", ">=", "<="):
                    val = series.dtype.type(float(raw))
                else:
                    val = raw
                if filter_op == "==":
                    filtered = df[series == val]
                elif filter_op == "!=":
                    filtered = df[series != val]
                elif filter_op == ">":
                    filtered = df[series > val]
                elif filter_op == "<":
                    filtered = df[series < val]
                elif filter_op == ">=":
                    filtered = df[series >= val]
                elif filter_op == "<=":
                    filtered = df[series <= val]
                elif filter_op == "contains":
                    filtered = df[series.astype(str).str.contains(raw, case=False, na=False)]
                st.caption(f"{len(filtered):,} of {len(df):,} rows match.")
            except (ValueError, TypeError):
                st.warning("Could not interpret that value for this column type.")

    st.dataframe(filtered.head(200))
    st.download_button(
        "⬇️ Download filtered data as CSV",
        data=tidy.sample_csv(filtered),
        file_name=f"{week}_{Path(fname).stem}_filtered.csv",
    )

    # ---- quick plot
    st.divider()
    st.subheader("Quick plot")
    num_cols = list(df.select_dtypes("number").columns)
    p1, p2 = st.columns(2)
    with p1:
        xcol = st.selectbox("X (numeric)", num_cols or ["(none)"])
    with p2:
        ycol = st.selectbox("Y (numeric)", num_cols or ["(none)"])
    if xcol in num_cols and ycol in num_cols and xcol != ycol:
        chart = filtered[[xcol, ycol]].dropna()
        if chart.empty:
            st.info("No non-null rows to plot after filtering.")
        else:
            st.line_chart(chart.set_index(xcol))
            st.bar_chart(chart[[ycol]])

# ---------------------------------------------------------------- projects

elif page == "📊 Projects":
    st.title("📊 Projects")
    st.caption("Ongoing analyses built on ingested weeks. Each project keeps its own logic in core/projects/.")

    project = st.radio(
        "Project",
        ["Open-Access Pricing (2026-12-29)"],
        horizontal=True,
    )

    if project.startswith("Open-Access Pricing"):
        from core.projects import oa_pricing

        st.subheader("📊 Open-Access Pricing")
        st.markdown(
            f"Based on `{tidy.week_dir(oa_pricing.WEEK) / oa_pricing.DATA_FILE}` — "
            "article processing charges (APCs) by journal and year."
        )
        st.caption(
            "Section numbering: **0** headline findings (repo questions) · **1** journal tables · **2** single-OECD field journals · "
            "**3** extreme journals · **4** OA status by publisher · **5** journals by OECD-field count. "
            "Sub-elements are numbered per section (e.g. 1.1, 2.3)."
        )

        if not tidy.is_ingested(oa_pricing.WEEK):
            st.warning(f"The {oa_pricing.WEEK} dataset isn't ingested yet. Use **Ingest a week** first.")
            st.stop()

        import altair as alt

        # ================= headline findings (0.x): answers to the repo's questions
        st.markdown("### 🎯 Headline findings")
        st.caption(
            "Visuals answering the dataset page's suggested questions. "
            "Numbered 0.1–0.3; detailed backup tables follow in sections 1–5."
        )

        # ---- 0.1 Q1: publisher revenue, gold vs hybrid
        st.markdown("#### 0.1 Which publishers make the most from APCs — gold or hybrid?")

        @st.cache_data
        def get_revenue():
            return oa_pricing.publisher_revenue()

        rev = get_revenue()
        rev_long = rev.melt(
            id_vars=["parent_publisher", "total"],
            value_vars=["gold", "hybrid"],
            var_name="oa_status",
            value_name="revenue",
        )
        rev_long["label"] = rev_long["oa_status"]
        st.altair_chart(
            alt.Chart(rev_long)
            .mark_bar()
            .encode(
                x=alt.X("revenue:Q", title="Estimated APC revenue ($, lower estimate)"),
                y=alt.Y("parent_publisher:N", sort=None, title=None),
                color=alt.Color(
                    "oa_status:N",
                    sort=["gold", "hybrid"],
                    scale=alt.Scale(domain=["gold", "hybrid"], range=["#d4a017", "#4a7ebb"]),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                tooltip=[
                    "parent_publisher:N",
                    alt.Tooltip("label:N", title="Status"),
                    alt.Tooltip("revenue:Q", format=",.0f", title="Revenue ($)"),
                ],
            )
            .properties(height=260),
            use_container_width=True,
        )
        st.caption(
            "Estimated as sum of countries.csv `apc_total` (= fractionalized publications × "
            "lower-estimate APC per journal-country-year). Lower-bound estimate: rows with "
            "non-numeric pricing ('per page' etc.) contribute $0. "
            f"Grand total ≈ ${rev['total'].sum():,.0f}."
        )

        # ---- 0.2 Q2: APC trend over the period
        st.markdown("#### 0.2 How have APCs changed over 2015–2018?")

        @st.cache_data
        def get_trend():
            return oa_pricing.apc_trend()

        trend = get_trend()
        trend_line = (
            alt.Chart(trend)
            .mark_line(point=True)
            .encode(
                x=alt.X("pub_year:O", title=None),
                y=alt.Y("mean:Q", title="Mean APC lower ($)"),
                color=alt.Color(
                    "oa_status:N",
                    sort=["all", "gold", "hybrid"],
                    scale=alt.Scale(domain=["all", "gold", "hybrid"],
                                    range=["#555555", "#d4a017", "#4a7ebb"]),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                tooltip=["oa_status:N", "pub_year:O",
                         alt.Tooltip("mean:Q", format=",.0f"),
                         alt.Tooltip("median:Q", format=",.0f")],
            )
            .properties(height=260)
        )
        trend_median = (
            alt.Chart(trend)
            .mark_line(point=True, strokeDash=[4, 4], opacity=0.55)
            .encode(
                x="pub_year:O",
                y=alt.Y("median:Q", title="Mean / median APC lower ($)"),
                color=alt.Color(
                    "oa_status:N",
                    sort=["all", "gold", "hybrid"],
                    scale=alt.Scale(domain=["all", "gold", "hybrid"],
                                    range=["#555555", "#d4a017", "#4a7ebb"]),
                    legend=None,
                ),
            )
        )
        st.altair_chart(trend_line + trend_median, use_container_width=True)
        st.caption(
            "Solid lines = mean, dashed = median (numeric APCs only). Overall APCs are "
            "roughly flat (~$2,670→$2,750 mean); hybrid creeps up while gold drifts down."
        )

        # ---- 0.3 Q3: which disciplines pay the most
        st.markdown("#### 0.3 Which disciplines pay the most to publish open access?")

        @st.cache_data
        def get_disciplines():
            return oa_pricing.discipline_distribution()

        disc = get_disciplines()
        st.altair_chart(
            alt.Chart(disc)
            .mark_bar(color="#4a7ebb")
            .encode(
                x=alt.X("oecd_major:N", sort=None, title=None,
                        axis=alt.Axis(labelAngle=-20, labelLimit=200)),
                y=alt.Y("mean:Q", title="Mean APC lower ($)"),
                tooltip=["oecd_major:N",
                         alt.Tooltip("mean:Q", format=",.0f"),
                         alt.Tooltip("median:Q", format=",.0f"),
                         "n:Q"],
            )
            .properties(height=280),
            use_container_width=True,
        )
        st.caption(
            "Mean APC by OECD major (single-discipline journal-years only). "
            "Spread is narrow — the median is $2,950–3,000 in every field — so "
            "differences between disciplines are small compared with differences "
            "between journals within a field."
        )

        st.divider()

        # ---- 1.0 interactive: cheapest journals for a selected OECD major
        st.markdown("#### 1.0 What journals *were* cheapest to publish to, for my OECD major?")

        @st.cache_data
        def get_major_list():
            m = oa_pricing.oecd_matrix()
            majors = [c for c in m.columns
                      if c not in ("source_title", "n_majors", "publisher")]
            return sorted(majors)

        major_pick = st.selectbox("OECD major", get_major_list(), key="major_10")

        @st.cache_data
        def get_major_journals(major: str):
            return oa_pricing.journals_by_major(major)

        mj = get_major_journals(major_pick)

        c1, c2 = st.columns([2, 1])
        with c1:
            hide_zeros = st.checkbox(
                "Hide $0-average journals (likely 'no charge' or missing data)",
                value=True,
                key="mj_hide_zeros",
            )
        with c2:
            mj_search = st.text_input("Filter journal", key="mj_search", placeholder="e.g. Nature")

        mj_view = mj
        if hide_zeros:
            mj_view = mj_view[mj_view["avg_apc_lower"] > 0]
        if mj_search.strip():
            mj_view = mj_view[mj_view["journal"].str.contains(mj_search.strip(), case=False, na=False)]

        st.caption(
            f"{len(mj_view):,} of {len(mj):,} journals associated with **{major_pick}** "
            "(including multi-field journals — see the Other majors column). "
            "Average APC (lower estimate) across all years, numeric values only; "
            "journals with no numeric pricing sort last."
        )
        # clickable journal table (ag-Grid): clicking a row loads the drilldown
        from st_aggrid import AgGrid, GridOptionsBuilder

        mj_display = (
            mj_view[["journal", "avg_apc_lower", "n_doi", "other_majors", "publisher",
                     "years_available", "n_years"]]
            .assign(**{"avg_apc_lower": lambda d: d["avg_apc_lower"].map(
                lambda v: f"${v:,.0f}" if pd.notna(v) else "n/a")})
            .rename(
                columns={
                    "journal": "Journal",
                    "avg_apc_lower": "Avg APC lower",
                    "n_doi": "Publications (DOIs)",
                    "other_majors": "Other OECD majors",
                    "publisher": "Publisher",
                    "years_available": "Years available",
                    "n_years": "N years",
                }
            )
        )

        gb = GridOptionsBuilder.from_dataframe(mj_display)
        gb.configure_selection(selection_mode="single", use_checkbox=False)
        gb.configure_column("Journal", header_name="Journal (click to drill down)")
        grid_options = gb.build()

        grid_response = AgGrid(
            mj_display,
            gridOptions=grid_options,
            height=420,
            fit_columns_on_grid_load=True,
            theme="streamlit",
        )

        selected = grid_response.get("selected_rows")
        if selected is not None and len(selected) > 0:
            row = selected[0] if isinstance(selected, list) else selected.iloc[0]
            clicked_journal = row["Journal"] if "Journal" in row else row.get("journal")
            if clicked_journal:
                st.session_state["_pending_dd"] = clicked_journal
                st.rerun()
        st.download_button(
            "⬇️ Download this table",
            data=tidy.sample_csv(mj_view),
            file_name=f"cheapest_journals_{major_pick.lower().replace(' ', '_').replace('&', 'and')}.csv",
            key="mj_dl",
        )

        # ---- 1.0 drilldown: author-base country profile for one journal
        st.divider()
        st.markdown("##### 🔎 Journal drilldown: where do its authors come from?")

        dd_options = mj_view["journal"].tolist()

        # a table click sets _pending_dd; the selectbox picks it up this rerun
        pending = st.session_state.pop("_pending_dd", None)
        if pending in dd_options:
            st.session_state["dd_journal"] = pending

        # keep the drilldown selection valid when the table view changes
        prev_pick = st.session_state.get("dd_journal")
        default_idx = dd_options.index(prev_pick) if prev_pick in dd_options else 0

        dd_pick = st.selectbox(
            "Journal (from the table above, or click a row in it)",
            dd_options,
            index=default_idx,
            key="dd_journal",
            help="Options follow the current table view (major + filters). "
                 "Clicking a journal in the table above selects it here.",
        )

        @st.cache_data
        def get_profile(journal: str):
            return oa_pricing.journal_country_profile(journal)

        try:
            profile = get_profile(dd_pick)
        except ValueError as exc:
            st.warning(str(exc))
            profile = None

        if profile:
            d1, d2, d3, d4 = st.columns(4)
            d1.metric("Avg APC lower (all years)",
                      f"${profile['avg_apc_lower']:,.0f}" if profile["avg_apc_lower"] is not None else "n/a")
            d2.metric("Publications (fractionalized)", f"{profile['total_n_dois']:,.0f}")
            d3.metric("Author countries", f"{profile['n_countries']}")
            d4.metric("Top author country", profile["top_country"] or "n/a")

            pc1, pc2 = st.columns([3, 2])
            with pc1:
                st.markdown("**Top author countries** (fractionalized publications)")
                st.altair_chart(
                    alt.Chart(profile["countries"])
                    .mark_bar(color="#4a7ebb")
                    .encode(
                        x=alt.X("n_dois:Q", title="Fractionalized publications"),
                        y=alt.Y("country:N", sort="-x", title=None,
                                axis=alt.Axis(labelLimit=200)),
                        tooltip=["country:N",
                                 alt.Tooltip("n_dois:Q", format=",.1f"),
                                 alt.Tooltip("share_pct:Q", format=".1f", title="Share %")],
                    )
                    .properties(height=340),
                    use_container_width=True,
                )
            with pc2:
                st.markdown("**Country detail** (top 15)")
                st.dataframe(
                    profile["countries"].rename(
                        columns={
                            "country": "Country",
                            "n_dois": "Publications",
                            "revenue": "Est. revenue ($)",
                            "share_pct": "Share %",
                        }
                    ).assign(**{
                        "Publications": lambda d: d["Publications"].round(1),
                        "Est. revenue ($)": lambda d: d["Est. revenue ($)"].round(0),
                        "Share %": lambda d: d["Share %"].round(1),
                    }),
                    hide_index=True,
                    height=340,
                )
            st.caption(
                "Countries are extracted from author affiliation addresses; publications are "
                "fractionalized across co-authors' countries. Revenue is the lower-estimate "
                "sum (n_dois × apc_lower) for that journal-country combination."
            )

        @st.cache_data
        def get_table():
            return oa_pricing.journal_table()

        table = get_table()

        st.markdown("#### 1.1 Journal-level APC table")

        # controls
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            search = st.text_input("Filter by journal name", placeholder="e.g. Cell, Nature, Diabetes...")
        with c2:
            sort_by = st.selectbox("Sort by", ["source_title", "n_years", "n_rows", "apc_lower_avg", "apc_upper_avg"])
        with c3:
            only_clean = st.checkbox("Numeric APCs only", value=False,
                                     help="Hide journals whose APC values include non-numeric text (e.g. 'per page')")

        view = table
        if search.strip():
            view = view[view["source_title"].str.contains(search.strip(), case=False, na=False)]
        if only_clean:
            view = view[~view["mixed_units"]]
        view = view.sort_values(sort_by, ascending=sort_by == "source_title",
                                na_position="last")

        m = st.columns(4)
        m[0].metric("Journals", f"{len(view):,}")
        m[1].metric("With numeric APCs", f"{(~view.mixed_units).sum():,}")
        m[2].metric("Avg lower APC (clean)", f"${view.loc[~view.mixed_units, 'apc_lower_avg'].mean():,.0f}")
        m[3].metric("Avg upper APC (clean)", f"${view.loc[~view.mixed_units, 'apc_upper_avg'].mean():,.0f}")

        display = view[["source_title", "years_available", "n_years", "n_rows",
                        "apc_lower_avg", "apc_upper_avg", "mixed_units"]].rename(
            columns={
                "years_available": "Years available",
                "n_years": "N years",
                "n_rows": "N rows (yrs × gold/hybrid)",
                "apc_lower_avg": "APC lower avg ($)",
                "apc_upper_avg": "APC upper avg ($)",
                "mixed_units": "Has non-numeric APCs",
            }
        )
        st.caption(
            "Each row in apc.csv is one journal-year-OA-status combination: a journal with 4 years "
            "of both gold and hybrid pricing has 8 rows. APC averages are across those rows "
            "(numeric values only)."
        )
        st.dataframe(display, hide_index=True)
        st.download_button(
            "⬇️ Download journal table as CSV",
            data=tidy.sample_csv(view),
            file_name="oa_pricing_journals.csv",
        )

        with st.expander("ℹ️ Notes on table 1.1"):
            st.markdown(
                """
                - **Years available** — span of publication years for that journal.
                  Contiguous years are shown as a range (`2015-2018`); gaps are listed
                  individually (`2015, 2018`).
                - **APC averages** — mean of the numeric values in `apc_ lower` /
                  `apc_ upper` across all rows (journal × year × OA-status combos)
                  for that title. Journals flagged *Has non-numeric APCs* (like
                  "480 per page") average only their numeric rows, and averages are
                  blank when no row is numeric.
                - Each journal has exactly one `source_id`, so grouping by title is
                  safe — the multiple rows per title are different years (and
                  gold/hybrid OA statuses), not duplicate IDs.
                """
            )

        # ---------------- report 2: field/discipline normalization
        st.divider()
        st.subheader("2. 🧭 Single OECD Major Field Journals")
        st.markdown(
            "Journals mapped to the OECD Fields of Science & Technology (Frascati) "
            "classification via `oecd.csv`, joined on journal + year + OA status."
        )

        @st.cache_data
        def get_field_table():
            return oa_pricing.field_table()

        ftable = get_field_table()
        fstats = ftable.attrs["stats"]

        st.markdown("#### 2.1 Field-level APC averages")
        c1, c2, c3 = st.columns(3)
        c1.metric("OECD fields", len(ftable))
        c2.metric("Journals mapped", f"{ftable['journal_count'].sum():,}")
        c3.metric("Rows dropped (multi-field)", f"{fstats['apc_rows_dropped_multi_field']:,}")

        fdisplay = ftable[["oecd_major", "journal_count", "apc_lower_avg", "apc_upper_avg"]].rename(
            columns={
                "oecd_major": "OECD Major",
                "journal_count": "Journal Count",
                "apc_lower_avg": "APC Lower Avg ($)",
                "apc_upper_avg": "APC Upper Avg ($)",
            }
        )
        st.dataframe(fdisplay, hide_index=True)

        with st.expander("⚠️ 2.1 Assumptions & exclusions (please read)", expanded=True):
            st.markdown(
                f"""
                **How fields were assigned**
                1. `oecd.csv` is joined to `apc.csv` on `source_id + pub_year + oa_status`.
                2. A journal-year can appear in `oecd.csv` multiple times (records are
                   fractionalized by country and discipline). We aggregate to one
                   OECD major per journal-year: its **most frequent** major, ties
                   broken alphabetically.
                3. **Journal-years spanning multiple OECD fields are excluded entirely**
                   ({fstats['journal_years_multi_field']:,} journal-years,
                   {fstats['apc_rows_dropped_multi_field']:,} of {fstats['apc_rows']:,} apc rows)
                   so no publication is double-counted across fields. This is a
                   deliberate simplification — it removes ~{fstats['apc_rows_dropped_multi_field'] / fstats['apc_rows']:.0%}
                   of rows, and those tend to be interdisciplinary journals.
                4. {fstats['journal_years_dropped_unmatched']} journal-years have no `oecd.csv`
                   record at all and are also excluded.
                5. APC averages use numeric-only parsing ("480 per page" style values
                   are skipped), same as the journal table above.

                **Consequence:** averages reflect *single-discipline* journal-years only.
                """
            )

        # ---------------- extreme journals viz
        st.divider()
        st.subheader("3. 💸 Most & least expensive journals")
        st.caption(
            "Average APC (lower estimate) across all years of data per journal, "
            "numeric values only. OECD majors shown are every field the journal "
            "appears under in oecd.csv."
        )

        include_zeros = st.checkbox(
            "Include $0-average journals in the least-expensive list",
            value=False,
            help="Some journals have only zero-valued APC rows (possibly 'no charge' or missing data). "
                 "Off by default so the bottom list shows real low prices, not zeros.",
        )

        @st.cache_data
        def get_extremes(zeros: bool):
            return oa_pricing.extreme_journals(include_zeros=zeros)

        extremes = get_extremes(include_zeros)

        import altair as alt

        ex_col1, ex_col2 = st.columns(2)
        for col, key, title, num, color in (
            (ex_col1, "top", "most expensive", "3.1", "#c0392b"),
            (ex_col2, "bottom", "least expensive", "3.2", "#2980b9"),
        ):
            with col:
                st.markdown(f"**{num} Top 5 {title}**")
                df_e = extremes[key].sort_values("apc_lower_avg")
                chart = (
                    alt.Chart(df_e)
                    .mark_bar(color=color)
                    .encode(
                        x=alt.X("apc_lower_avg:Q", title="Avg APC lower ($)"),
                        y=alt.Y("journal:N", sort=None, title=None, axis=alt.Axis(labelLimit=250)),
                        tooltip=["journal:N", "apc_lower_avg:Q", "oecd_majors:N", "publisher:N"],
                    )
                    .properties(height=220)
                )
                st.altair_chart(chart, use_container_width=True)
                st.dataframe(
                    df_e[["journal", "oecd_majors", "publisher", "apc_lower_avg", "n_rows"]].rename(
                        columns={
                            "journal": "Journal",
                            "oecd_majors": "OECD majors",
                            "publisher": "Publisher",
                            "apc_lower_avg": "Avg APC lower ($)",
                            "n_rows": "Rows",
                        }
                    ),
                    hide_index=True,
                )

        # ---- pie chart: journal distribution by OECD major (single-OECD journals)
        st.divider()
        st.markdown("#### 2.2 🥧 Journal distribution by OECD major (single-OECD journals)")

        @st.cache_data
        def get_single_majors():
            return oa_pricing.single_field_yearly()

        sy_majors = get_single_majors()
        major_counts = sy_majors["oecd_major"].value_counts()

        import altair as alt

        # legend label carries the journal count: "SOCIAL SCIENCES (n = 1,085)"
        pie_df = pd.DataFrame(
            {
                "oecd_major": major_counts.index,
                "label": [f"{m} (n = {c:,})" for m, c in major_counts.items()],
                "count": major_counts.values,
            }
        )
        st.altair_chart(
            alt.Chart(pie_df)
            .mark_arc(innerRadius=50)
            .encode(
                theta=alt.Theta("count:Q"),
                color=alt.Color("label:N", legend=alt.Legend(title=None, orient="right")),
                tooltip=["label:N", "count:Q"],
            )
            .configure_legend(labelLimit=0, labelFontSize=13)
            .properties(height=360),
            use_container_width=True,
        )

        # ---- per-year averages table by major
        st.markdown("#### 2.3 APC averages by OECD major and year (single-OECD journals)")
        st.caption(
            "Each cell averages the numeric APCs of the journals in that major "
            "with data in that year. The (n=...) in each year header is the TOTAL "
            "number of single-OECD journals with data in that year, across all majors. "
            "Change % compares the first and last year columns; because journal "
            "composition differs by year, it is approximate (mix-shift, not pure price change)."
        )

        @st.cache_data
        def get_by_year():
            return oa_pricing.single_field_by_year()

        byear = get_by_year()
        year_cols = sorted(
            {c.split("_")[0] for c in byear.columns if c.endswith(("_lower", "_upper", "_count"))}
        )

        # total journal count per year across all majors (a journal belongs to
        # exactly one major, so counts simply add)
        total_by_year = {y: int(byear[f"{y}_count"].sum()) for y in year_cols}

        # fixed column headers -> compact table, no horizontal scrolling
        header_cols = (
            ["OECD Major"]
            + [f"{y} (n={total_by_year[y]:,})" for y in year_cols]
            + ["Change % (lower)", "Change % (upper)"]
        )
        rows_out = []
        for _, r in byear.iterrows():
            row = {"OECD Major": r["oecd_major"]}
            for y in year_cols:
                row[f"{y} (n={total_by_year[y]:,})"] = f"${r[f'{y}_lower']:,.0f} / ${r[f'{y}_upper']:,.0f}"
            row["Change % (lower)"] = f"{r['change_lower_pct']:+.1f}%"
            row["Change % (upper)"] = f"{r['change_upper_pct']:+.1f}%"
            rows_out.append(row)
        st.dataframe(pd.DataFrame(rows_out, columns=header_cols), hide_index=True)
        st.download_button(
            "⬇️ Download by-year table",
            data=tidy.sample_csv(byear),
            file_name="single_oecd_by_year.csv",
            key="sby_dl",
        )

        # ---- 2.4 author geography by OECD major
        st.divider()
        st.markdown("#### 2.4 🌍 Author geography by OECD major")
        st.caption(
            "Where publications in each discipline come from (author affiliation countries). "
            "Top 15 countries per major + an 'Other' bucket; stacks show share % of that "
            "major's fractionalized publications, so columns are comparable across majors. "
            "Single-discipline journal-years only (same exclusions as 2.1)."
        )

        @st.cache_data
        def get_country_mix():
            return oa_pricing.countries_by_major()

        cmix = get_country_mix()

        # consistent colors: same country -> same color across majors
        country_totals = cmix[cmix["country"] != cmix["country"].str.startswith("Other")]
        country_order = (
            country_totals.groupby("country")["n_dois"].sum()
            .sort_values(ascending=False).index.tolist()
        )
        cmix["country_ord"] = pd.Categorical(
            cmix["country"],
            categories=country_order + [c for c in cmix["country"].unique() if c not in country_order],
            ordered=True,
        )

        st.altair_chart(
            alt.Chart(cmix)
            .mark_bar()
            .encode(
                x=alt.X("oecd_major:N", sort=None, title=None,
                        axis=alt.Axis(labelAngle=-20, labelLimit=200)),
                y=alt.Y("share_pct:Q", stack="normalize", title="Share of major's publications"),
                color=alt.Color(
                    "country_ord:N",
                    sort=country_order,
                    legend=alt.Legend(title="Country", orient="right", columns=2,
                                      labelLimit=160),
                ),
                order=alt.Order("country_ord:N"),
                tooltip=[
                    "oecd_major:N",
                    "country:N",
                    alt.Tooltip("n_dois:Q", format=",.0f", title="Publications"),
                    alt.Tooltip("share_pct:Q", format=".1f", title="Share %"),
                ],
            )
            .properties(height=420),
            use_container_width=True,
        )
        st.download_button(
            "⬇️ Download country mix table",
            data=tidy.sample_csv(cmix),
            file_name="countries_by_oecd_major.csv",
            key="cmix_dl",
        )

        # ---------------- report 4: OA status by publisher
        st.divider()
        st.subheader("4. 🏷️ OA status by publisher")
        st.caption(
            "Gold vs hybrid OA rows per publisher (all years combined). "
            "Rows are journal-year-OA-status records from apc.csv — counts "
            "reflect the dataset's record mix, not publications or journals. "
            "oa_status is an Unpaywall (April 2022) classification."
        )

        @st.cache_data
        def get_oa_status():
            return oa_pricing.oa_status_by_publisher()

        oa_status = get_oa_status()

        st.markdown("#### 4.1 Stacked share of gold vs hybrid rows by publisher")
        # share within each publisher sums to 100% per column
        long_oa = oa_status.melt(
            id_vars=["parent_publisher", "total", "gold_share_pct"],
            value_vars=["gold", "hybrid"],
            var_name="oa_status",
            value_name="rows",
        )
        long_oa["share_pct"] = long_oa["rows"] / long_oa["total"] * 100
        long_oa["label"] = long_oa.apply(
            lambda r: f"{r['oa_status']} (n = {int(r['rows']):,})", axis=1
        )
        # fixed colors per status, consistent across publishers; legend shows
        # each status once with the publisher-wide share range
        status_order = ["gold", "hybrid"]
        status_colors = {"gold": "#d4a017", "hybrid": "#4a7ebb"}
        st.altair_chart(
            alt.Chart(long_oa)
            .mark_bar()
            .encode(
                x=alt.X("parent_publisher:N", sort=None, title=None),
                y=alt.Y("share_pct:Q", stack="normalize", title="Share of publisher rows"),
                color=alt.Color(
                    "oa_status:N",
                    sort=status_order,
                    scale=alt.Scale(domain=status_order, range=[status_colors[s] for s in status_order]),
                    legend=alt.Legend(title=None, orient="top", labelExpr="datum.label"),
                ),
                order=alt.Order("oa_status:N", sort="descending"),
                tooltip=[
                    "parent_publisher:N",
                    "label:N",
                    alt.Tooltip("share_pct:Q", format=".1f", title="Share %"),
                ],
            )
            .properties(height=340),
            use_container_width=True,
        )

        st.markdown("#### 4.2 Gold/hybrid counts and shares table")
        st.dataframe(
            oa_status.rename(
                columns={
                    "parent_publisher": "Publisher",
                    "gold": "Gold rows",
                    "hybrid": "Hybrid rows",
                    "total": "Total rows",
                    "gold_share_pct": "Gold share %",
                }
            ).assign(**{"Gold share %": lambda d: d["Gold share %"].round(1)}),
            hide_index=True,
        )
        st.download_button(
            "⬇️ Download OA status table",
            data=tidy.sample_csv(oa_status),
            file_name="oa_status_by_publisher.csv",
            key="oa_dl",
        )

        # ---------------- report 5: journals grouped by number of OECD fields
        st.divider()
        st.subheader("5. 🗂️ Journals by number of OECD fields")
        st.caption(
            "How many distinct OECD fields each journal appears under in oecd.csv "
            "(across its whole history). Note: the single-field report above instead "
            "drops individual journal-*years* that span multiple fields."
        )

        @st.cache_data
        def get_pub_matrix():
            return oa_pricing.publisher_by_major()

        pmatrix = get_pub_matrix()
        max_majors = int(pmatrix["n_majors"].max())

        for n in range(1, max_majors + 1):
            grp = pmatrix[pmatrix["n_majors"] == n]
            label = {
                1: "single-OECD",
                2: "dual-OECD",
                3: "triple-OECD",
            }.get(n, f"{n}-field")
            with st.expander(f"**{label}** — {len(grp):,} journals", expanded=(n == 1)):
                if n == 1:
                    st.markdown("#### 5.1 Single-OECD journal lists & earliest/latest APC table")
                    st.caption(
                        "APC averages in the journal's earliest vs. latest year present in the data "
                        "(numeric values only; a journal-year can mix gold and hybrid rows)."
                    )
                    show = grp[["journal", "publisher"]].sort_values("journal")
                    st.dataframe(show, hide_index=True, height=min(400, 35 + 35 * len(show)))

                    @st.cache_data
                    def get_single_yearly():
                        return oa_pricing.single_field_yearly()

                    sy = get_single_yearly()
                    st.markdown("#### 5.2 Earliest vs. latest year APC averages (single-OECD journals)")
                    c1, c2 = st.columns(2)
                    with c1:
                        yr_search = st.text_input("Filter journal", key="sy_search", placeholder="e.g. Cell")
                    with c2:
                        major_filter = st.selectbox(
                            "OECD major", ["(all)"] + sorted(sy["oecd_major"].unique()), key="sy_major"
                        )
                    view = sy
                    if yr_search.strip():
                        view = view[view["journal"].str.contains(yr_search.strip(), case=False, na=False)]
                    if major_filter != "(all)":
                        view = view[view["oecd_major"] == major_filter]
                    changed = view[view["earliest_year"] != view["latest_year"]]
                    st.caption(
                        f"{len(view):,} journals shown · {len(changed):,} have different earliest/latest years "
                        f"(the rest: {(view['earliest_year'] == view['latest_year']).sum():,} — single year or same endpoints)"
                    )
                    st.dataframe(
                        view[
                            ["journal", "oecd_major", "publisher",
                             "earliest_year", "earliest_apc_lower_avg", "earliest_apc_upper_avg",
                             "latest_year", "latest_apc_lower_avg", "latest_apc_upper_avg"]
                        ].rename(
                            columns={
                                "journal": "Journal",
                                "oecd_major": "OECD Major",
                                "publisher": "Publisher",
                                "earliest_year": "Earliest Yr",
                                "earliest_apc_lower_avg": "Earliest APC lower ($)",
                                "earliest_apc_upper_avg": "Earliest APC upper ($)",
                                "latest_year": "Latest Yr",
                                "latest_apc_lower_avg": "Latest APC lower ($)",
                                "latest_apc_upper_avg": "Latest APC upper ($)",
                            }
                        ),
                        hide_index=True,
                        height=400,
                    )
                    st.download_button(
                        "⬇️ Download earliest/latest table",
                        data=tidy.sample_csv(view),
                        file_name="single_oecd_earliest_latest.csv",
                        key="sy_dl",
                    )
                else:
                    st.markdown(f"#### 5.{n} {label.capitalize()} journal list")
                    show = grp[["journal", "publisher"]].sort_values("journal")
                    st.dataframe(show, hide_index=True, height=min(400, 35 + 35 * len(show)))
                    major_cols = [c for c in grp.columns if c not in ("journal", "publisher", "n_majors")]
                    with st.expander("Which fields? (row counts per field)"):
                        st.dataframe(
                            grp[["journal"] + major_cols].set_index("journal"),
                            height=min(400, 35 + 35 * len(grp)),
                        )