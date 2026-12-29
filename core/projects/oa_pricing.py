"""Shared logic for the open-access APC project (2026-12-29 dataset)."""
from __future__ import annotations

import re

import pandas as pd

from .. import tidy

WEEK = "2026-12-29"
DATA_FILE = "apc.csv"

# The apc_ lower/upper columns are text: "5200", "480 per page",
# "200 if over 8 pages", etc. ~98% are plain numbers.
_NUM_RE = re.compile(r"^\$?\s*([\d,]+(?:\.\d+)?)\s*$")


def _parse_apc(value) -> float | None:
    """Extract a number from an APC string; None if not a plain numeric."""
    m = _NUM_RE.match(str(value))
    return float(m.group(1).replace(",", "")) if m else None


def _year_range(years: list[int]) -> str:
    """[2015, 2016, 2017, 2018] -> '2015-2018'; [2016, 2018] -> '2016, 2018'."""
    years = sorted(years)
    if len(years) == 1:
        return str(years[0])
    contiguous = years == list(range(years[0], years[-1] + 1))
    return f"{years[0]}-{years[-1]}" if contiguous else ", ".join(map(str, years))


def field_table(week: str = WEEK) -> pd.DataFrame:
    """
    Second report: averages grouped by OECD major field.

    Join strategy (documented assumptions):
      - oecd.csv is joined to apc.csv on source_id + pub_year + oa_status.
      - oecd.csv can hold multiple rows per journal-year (fractionalized by
        country and discipline), so the join can fan out and leave some apc
        rows unmatched. We therefore aggregate oecd to journal-year level
        first: a journal-year gets ONE oecd_major = its most frequent major
        (ties broken alphabetically for determinism).
      - JOURNAL YEARS THAT SPAN MULTIPLE OECD FIELDS ARE DROPPED entirely
        (see field_table_stats for the count) so no row is double-counted
        across fields.
      - APC averages use the same numeric-only parsing as journal_table().
    """
    apc = tidy.load_frame(week, DATA_FILE)
    oecd = tidy.load_frame(week, "oecd.csv")

    keys = ["source_id", "pub_year", "oa_status"]

    # One row per journal-year: modal oecd_major, plus a flag for multi-field years
    jy = (
        oecd.groupby(keys + ["oecd_major"], as_index=False)
        .size()
        .rename(columns={"size": "n"})
        .sort_values(keys + ["oecd_major", "n"], ascending=[True, True, True, True, False])
    )
    multi = jy.groupby(keys)["oecd_major"].transform("nunique") > 1
    multi_years = set(map(tuple, jy.loc[multi, keys].drop_duplicates().to_numpy()))
    jy_single = jy[~multi].copy()
    # keep only the modal row per journal-year
    jy_single = (
        jy_single.sort_values(keys + ["n"], ascending=[True, True, True, False])
        .groupby(keys, as_index=False)
        .first()
    )

    merged = apc.merge(jy_single[keys + ["oecd_major"]], on=keys, how="inner")

    # journal-years with no oecd record at all (not multi-field — just absent)
    apc_keys = set(map(tuple, apc[keys].to_numpy()))
    matched_keys = set(map(tuple, merged[keys].drop_duplicates().to_numpy()))
    dropped_unmatched = len(apc_keys - matched_keys - multi_years)

    merged["_lower"] = merged["apc_ lower"].map(_parse_apc)
    merged["_upper"] = merged["apc_ upper"].map(_parse_apc)

    out = (
        merged.groupby("oecd_major", as_index=False)
        .agg(
            journal_count=("source_title", "nunique"),
            n_rows=("source_title", "size"),
            apc_lower_avg=("_lower", "mean"),
            apc_upper_avg=("_upper", "mean"),
        )
        .sort_values("journal_count", ascending=False)
        .reset_index(drop=True)
    )

    apc_multi_rows = apc[apc[keys].apply(tuple, axis=1).isin(multi_years)]

    out.attrs["stats"] = {
        "apc_rows": len(apc),
        "matched_rows": len(merged),
        "apc_rows_dropped_multi_field": len(apc_multi_rows),
        "journal_years_multi_field": len(multi_years),
        "journal_years_dropped_unmatched": dropped_unmatched,
    }
    return out


def oecd_matrix(week: str = WEEK) -> pd.DataFrame:
    """
    One row per journal: counts of oecd.csv rows per OECD major, plus
    n_majors (number of distinct fields the journal appears under).

    Journals with no oecd.csv record are excluded. Note: n_majors here counts
    fields across the journal's whole history; field_table() instead drops
    individual journal-YEARS that span multiple fields.
    """
    apc = tidy.load_frame(week, DATA_FILE)
    oecd = tidy.load_frame(week, "oecd.csv")

    id_to_title = apc.drop_duplicates("source_id").set_index("source_id")["source_title"]
    oecd = oecd.copy()
    oecd["source_title"] = oecd["source_id"].map(id_to_title)
    oecd = oecd.dropna(subset=["source_title"])

    majors = sorted(oecd["oecd_major"].unique())
    counts = (
        oecd.groupby(["source_title", "oecd_major"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=majors, fill_value=0)
    )
    counts["n_majors"] = (counts > 0).sum(axis=1)
    out = counts.reset_index().sort_values(
        ["n_majors", "source_title"], ascending=[False, True]
    )
    # attach publisher (each title has exactly one source_id, verified)
    title_to_pub = apc.groupby("source_title")["parent_publisher"].first()
    out["publisher"] = out["source_title"].map(title_to_pub)
    return out


def publisher_by_major(week: str = WEEK) -> pd.DataFrame:
    """
    Journals (title + parent_publisher) grouped by how many OECD fields they
    span. Publisher comes from apc.csv (verified one per journal via source_id).
    """
    return oecd_matrix(week).rename(columns={"source_title": "journal"})


def single_field_yearly(week: str = WEEK) -> pd.DataFrame:
    """
    Single-OECD journals with earliest/latest year APC averages.

    Definitions (assumptions):
      - "single-OECD" = journal appears under exactly one OECD major across
        its whole history (n_majors == 1 in oecd_matrix).
      - earliest/latest year = the journal's own min/max pub_year present in
        apc.csv (journals may have gaps or start/end early — see
        year_coverage_notes).
      - APC averages = mean of numeric apc_ lower/upper values across that
        journal's rows in the earliest/latest year (a journal-year can have
        both gold and hybrid rows).
    """
    apc = tidy.load_frame(week, DATA_FILE)
    matrix = oecd_matrix(week)

    single = matrix[matrix["n_majors"] == 1].copy()
    major_cols = [c for c in matrix.columns if c not in ("source_title", "n_majors", "publisher")]
    # per row, exactly one major column is nonzero (n_majors == 1)
    single = single.loc[:, ["source_title", "n_majors"] + major_cols]
    single["oecd_major"] = single[major_cols].idxmax(axis=1)
    single = single.drop(columns=major_cols + ["n_majors"])
    single["publisher"] = single["source_title"].map(
        apc.groupby("source_title")["parent_publisher"].first()
    )
    single = single.rename(columns={"source_title": "journal"})

    titles = set(single["journal"])
    sub = apc[apc["source_title"].isin(titles)].copy()
    sub["_lower"] = sub["apc_ lower"].map(_parse_apc)
    sub["_upper"] = sub["apc_ upper"].map(_parse_apc)

    # averages across all rows within each journal-year (gold+hybrid)
    yearly = (
        sub.groupby(["source_title", "pub_year"], as_index=False)
        .agg(apc_lower_avg=("_lower", "mean"), apc_upper_avg=("_upper", "mean"), n_rows=("pub_year", "size"))
    )

    # each journal's earliest and latest year present in apc.csv
    first = yearly.loc[yearly.groupby("source_title")["pub_year"].idxmin()].set_index("source_title")
    last = yearly.loc[yearly.groupby("source_title")["pub_year"].idxmax()].set_index("source_title")

    out = single.set_index("journal")
    for prefix, frame in (("earliest", first), ("latest", last)):
        out[f"{prefix}_year"] = frame["pub_year"]
        out[f"{prefix}_apc_lower_avg"] = frame["apc_lower_avg"]
        out[f"{prefix}_apc_upper_avg"] = frame["apc_upper_avg"]
    return out.reset_index()


def single_field_by_year(week: str = WEEK) -> pd.DataFrame:
    """
    Single-OECD journals: per calendar year (2015..latest present), the
    numeric-only APC lower/upper averages across all journals in that major
    that have data in that year, plus the journal count.

    Missing years are handled by construction: each year column uses only the
    journals present in that year, so the journal count varies by year.
    The `change_pct` column compares the FIRST and LAST calendar-year
    columns (approximate change, since journal composition differs by year).
    """
    apc = tidy.load_frame(week, DATA_FILE)
    matrix = oecd_matrix(week)
    major_cols = [c for c in matrix.columns if c not in ("source_title", "n_majors", "publisher")]

    single = matrix[matrix["n_majors"] == 1].copy()
    single = single.loc[:, ["source_title"] + major_cols]
    single["oecd_major"] = single[major_cols].idxmax(axis=1)

    titles = set(single["source_title"])
    sub = apc[apc["source_title"].isin(titles)].copy()
    sub["_lower"] = sub["apc_ lower"].map(_parse_apc)
    sub["_upper"] = sub["apc_ upper"].map(_parse_apc)
    sub = sub.merge(single[["source_title", "oecd_major"]], on="source_title")

    years = sorted(sub["pub_year"].unique())
    first_year, last_year = years[0], years[-1]

    rows = []
    for major, grp in sub.groupby("oecd_major"):
        row = {"oecd_major": major}
        for y in years:
            ygrp = grp[grp["pub_year"] == y]
            row[f"{y}_lower"] = ygrp["_lower"].mean()
            row[f"{y}_upper"] = ygrp["_upper"].mean()
            row[f"{y}_count"] = ygrp["source_title"].nunique()
        fl, ll = row[f"{first_year}_lower"], row[f"{last_year}_lower"]
        fu, lu = row[f"{first_year}_upper"], row[f"{last_year}_upper"]
        row["change_lower_pct"] = (ll - fl) / fl * 100 if fl else None
        row["change_upper_pct"] = (lu - fu) / fu * 100 if fu else None
        rows.append(row)

    return pd.DataFrame(rows).sort_values("oecd_major").reset_index(drop=True)


def journal_table(week: str = WEEK) -> pd.DataFrame:
    """
    One row per source_title:
      - years_available: range like '2015-2018', or comma list if gaps
      - apc_lower_avg / apc_upper_avg: mean of numeric APC values across
        all rows (journal-year-OA combinations) for that title
      - n_rows: how many rows went into the averages
      - mixed_units: True if any row had a non-numeric APC (e.g. 'per page'),
        meaning the average only covers the numeric rows
    """
    df = tidy.load_frame(week, DATA_FILE)
    df["_lower"] = df["apc_ lower"].map(_parse_apc)
    df["_upper"] = df["apc_ upper"].map(_parse_apc)

    rows = []
    for title, grp in df.groupby("source_title"):
        rows.append(
            {
                "source_title": title,
                "years_available": _year_range(grp["pub_year"].unique().tolist()),
                "n_years": grp["pub_year"].nunique(),
                "n_rows": len(grp),
                "apc_lower_avg": grp["_lower"].mean(),
                "apc_upper_avg": grp["_upper"].mean(),
                "mixed_units": bool(grp["_lower"].isna().any() or grp["_upper"].isna().any()),
            }
        )
    out = pd.DataFrame(rows)
    out = out.sort_values("source_title").reset_index(drop=True)
    return out


def extreme_journals(week: str = WEEK, n: int = 5, include_zeros: bool = False) -> dict[str, pd.DataFrame]:
    """
    The n most-expensive and n least-expensive journals by their all-years
    average APC (lower estimate), with the OECD majors each journal is
    associated with (from oecd_matrix counts).

    Assumptions:
      - "expensive" = mean of numeric apc_ lower values across ALL of the
        journal's rows (all years, gold+hybrid). Journals with no numeric
        values (e.g. 'per page' pricing) are excluded. For the least-
        expensive side, journals whose average is exactly $0 (i.e. only
        zero-valued APC rows, likely 'no charge' or missing data) are
        excluded unless include_zeros=True, since alphabetical ordering
        would otherwise dominate the bottom list.
      - oecd_majors lists every major the journal appears under in oecd.csv,
        e.g. 'MEDICAL AND HEALTH SCIENCES; NATURAL SCIENCES'.
      - Journals with no oecd.csv record get '(no oecd record)'.
    """
    df = tidy.load_frame(week, DATA_FILE)
    matrix = oecd_matrix(week).set_index("source_title")
    major_cols = [c for c in matrix.columns if c not in ("n_majors", "publisher")]

    df = df.copy()
    df["_lower"] = df["apc_ lower"].map(_parse_apc)

    per_journal = (
        df.dropna(subset=["_lower"])
        .groupby("source_title", as_index=False)
        .agg(apc_lower_avg=("_lower", "mean"), n_rows=("source_title", "size"))
    )

    def majors_for(title: str) -> str:
        if title not in matrix.index:
            return "(no oecd record)"
        row = matrix.loc[title]
        found = [c for c in major_cols if row[c] > 0]
        return "; ".join(found) if found else "(no oecd record)"

    per_journal["oecd_majors"] = per_journal["source_title"].map(majors_for)
    per_journal["publisher"] = per_journal["source_title"].map(
        df.groupby("source_title")["parent_publisher"].first()
    )
    per_journal = per_journal.rename(columns={"source_title": "journal"})

    pool = per_journal if include_zeros else per_journal[per_journal["apc_lower_avg"] > 0]
    top = pool.nlargest(n, "apc_lower_avg").reset_index(drop=True)
    bottom = pool.nsmallest(n, "apc_lower_avg").reset_index(drop=True)
    return {"top": top, "bottom": bottom}


def oa_status_by_publisher(week: str = WEEK) -> pd.DataFrame:
    """
    Gold vs hybrid row counts per publisher (all years combined).
    Rows are journal-year-OA-status records, so counts reflect the
    dataset's record mix, not publications or journals.
    """
    df = tidy.load_frame(week, DATA_FILE)
    out = (
        df.groupby(["parent_publisher", "oa_status"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=["gold", "hybrid"], fill_value=0)
    )
    out["total"] = out.sum(axis=1)
    out["gold_share_pct"] = out["gold"] / out["total"] * 100
    return out.sort_values("total", ascending=False).reset_index()


def publisher_revenue(week: str = WEEK) -> pd.DataFrame:
    """
    Q1: estimated APC revenue by publisher and OA status.

    Estimated as sum(countries.apc_total), which the dataset computes as
    n_dois (fractionalized publications) x apc_lower per journal-country-year.
    Rows with non-numeric apc_total (e.g. 'per page' pricing) contribute 0
    and are counted in `excluded_rows` — revenue is a lower-bound estimate.
    """
    c = tidy.load_frame(week, "countries.csv")
    clean = c["apc_total"].str.replace(r"[$,]", "", regex=True)
    rev = pd.to_numeric(clean, errors="coerce")
    c["_rev"] = rev.fillna(0.0)
    c["_excluded"] = rev.isna()

    by_pub = (
        c.groupby(["parent_publisher", "oa_status"], as_index=False)
        .agg(revenue=("_rev", "sum"), excluded_rows=("_excluded", "sum"))
    )
    pivot = by_pub.pivot_table(
        index="parent_publisher", columns="oa_status", values="revenue", fill_value=0
    )
    excl = by_pub.groupby("parent_publisher")["excluded_rows"].sum()
    out = pivot.reindex(columns=["gold", "hybrid"], fill_value=0)
    out["total"] = out.sum(axis=1)
    out["excluded_rows"] = excl
    out["gold_share_pct"] = out["gold"] / out["total"] * 100
    return out.sort_values("total", ascending=False).reset_index()


def apc_trend(week: str = WEEK) -> pd.DataFrame:
    """
    Q2: how APCs changed over 2015-2018. Mean and median of numeric
    apc_lower values per year, overall and split by OA status.
    """
    df = tidy.load_frame(week, DATA_FILE)
    df["_lower"] = df["apc_ lower"].map(_parse_apc)
    num = df.dropna(subset=["_lower"])

    rows = []
    for y, grp in num.groupby("pub_year"):
        for status, sub in [("all", grp), ("gold", grp[grp["oa_status"] == "gold"]),
                            ("hybrid", grp[grp["oa_status"] == "hybrid"])]:
            rows.append(
                {
                    "pub_year": int(y),
                    "oa_status": status,
                    "mean": sub["_lower"].mean(),
                    "median": sub["_lower"].median(),
                    "n": len(sub),
                }
            )
    return pd.DataFrame(rows)


def discipline_distribution(week: str = WEEK) -> pd.DataFrame:
    """
    Q3: which disciplines pay the most. Median + quartiles of numeric
    apc_lower per OECD major (single-discipline journal-years only,
    same exclusion rule as field_table).
    """
    apc = tidy.load_frame(week, DATA_FILE)
    oecd = tidy.load_frame(week, "oecd.csv")
    keys = ["source_id", "pub_year", "oa_status"]

    jy = (
        oecd.groupby(keys + ["oecd_major"], as_index=False)
        .size()
        .rename(columns={"size": "n"})
        .sort_values(keys + ["oecd_major", "n"], ascending=[True, True, True, True, False])
    )
    multi = jy.groupby(keys)["oecd_major"].transform("nunique") > 1
    jy_single = jy[~multi].sort_values(keys + ["n"], ascending=[True, True, True, False])
    jy_single = jy_single.groupby(keys, as_index=False).first()

    merged = apc.merge(jy_single[keys + ["oecd_major"]], on=keys, how="inner")
    merged["_lower"] = merged["apc_ lower"].map(_parse_apc)
    num = merged.dropna(subset=["_lower"])

    out = (
        num.groupby("oecd_major")["_lower"]
        .agg(median="median", q25=lambda s: s.quantile(0.25), q75=lambda s: s.quantile(0.75),
             mean="mean", n="size")
        .sort_values("median", ascending=False)
        .reset_index()
    )
    return out


def journals_by_major(major: str, week: str = WEEK) -> pd.DataFrame:
    """
    1.0 interactive: journals associated with an OECD major, cheapest first.

    A journal is "associated" with a major if it appears under that major ANY
    where in oecd.csv (single- or multi-field journals both included).
    Columns:
      - avg_apc_lower: mean of numeric apc_ lower across ALL the journal's
        rows (all years, gold+hybrid) — None if no numeric values
      - other_majors: the journal's other OECD majors, semicolon-joined
        (empty for single-field journals)
      - publisher, years_available, n_years
    Sorted cheapest -> most expensive; journals with no numeric APC sort last.
    """
    apc = tidy.load_frame(week, DATA_FILE)
    oecd = tidy.load_frame(week, "oecd.csv")

    id_to_title = apc.drop_duplicates("source_id").set_index("source_id")["source_title"]
    oecd = oecd.copy()
    oecd["source_title"] = oecd["source_id"].map(id_to_title)
    oecd = oecd.dropna(subset=["source_title"])

    majors = sorted(oecd["oecd_major"].unique())
    counts = (
        oecd.groupby(["source_title", "oecd_major"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=majors, fill_value=0)
    )

    if major not in counts.columns:
        raise ValueError(f"Unknown OECD major: {major}")

    selected = counts[counts[major] > 0].index
    others = [c for c in majors if c != major]
    other_majors = (
        counts.loc[selected, others]
        .apply(lambda row: "; ".join(c for c in others if row[c] > 0), axis=1)
    )

    df = apc[apc["source_title"].isin(selected)].copy()
    df["_lower"] = df["apc_ lower"].map(_parse_apc)

    agg = df.groupby("source_title").agg(
        avg_apc_lower=("_lower", "mean"),
        n_doi=("n_doi", "sum"),
        n_years=("pub_year", "nunique"),
        years_available=("pub_year", lambda ys: _year_range(sorted(set(ys)))),
        publisher=("parent_publisher", "first"),
    )
    agg["other_majors"] = other_majors
    agg = agg.reset_index().rename(columns={"source_title": "journal"})

    # cheapest first; journals without numeric APCs (NaN) go to the end
    agg = agg.sort_values("avg_apc_lower", na_position="last").reset_index(drop=True)
    return agg


def journal_country_profile(journal: str, week: str = WEEK, top_n: int = 15) -> dict:
    """
    Drilldown for one journal: author-base country mix + publication volume.

    Returns a dict with:
      - countries: DataFrame of top_n countries by fractionalized n_dois,
        with share % and the journal's average APC in each country-year
        context (apc_total summed per country, lower estimate)
      - total_n_dois: fractionalized publications summed over all years
      - n_countries: distinct countries the journal's authors came from
      - top_country: country with the most fractionalized publications
      - avg_apc_lower: all-years mean numeric APC (same as 1.0 table)
      - years: list of pub_years present
    """
    apc = tidy.load_frame(week, DATA_FILE)
    c = tidy.load_frame(week, "countries.csv")

    sub = apc[apc["source_title"] == journal]
    if sub.empty:
        raise ValueError(f"Journal not found in apc.csv: {journal}")
    ids = set(sub["source_id"])

    cs = c[c["source_id"].isin(ids)].copy()
    clean = cs["apc_total"].str.replace(r"[$,]", "", regex=True)
    cs["_rev"] = pd.to_numeric(clean, errors="coerce").fillna(0.0)

    by_country = (
        cs.groupby("country", as_index=False)
        .agg(n_dois=("n_dois", "sum"), revenue=("_rev", "sum"))
        .sort_values("n_dois", ascending=False)
    )
    by_country["share_pct"] = by_country["n_dois"] / by_country["n_dois"].sum() * 100

    sub_lower = sub["apc_ lower"].map(_parse_apc)

    return {
        "countries": by_country.head(top_n).reset_index(drop=True),
        "total_n_dois": float(cs["n_dois"].sum()),
        "n_countries": int(cs["country"].nunique()),
        "top_country": by_country.iloc[0]["country"] if len(by_country) else None,
        "avg_apc_lower": float(sub_lower.mean()) if sub_lower.notna().any() else None,
        "years": sorted(sub["pub_year"].unique().tolist()),
    }


def countries_by_major(week: str = WEEK, top_n: int = 15) -> pd.DataFrame:
    """
    Stacked-column data: author-base country mix per OECD major.

    Single-discipline journal-years only (same mapping/exclusion as
    field_table). For each major: top_n countries by fractionalized
    publications + an 'Other (...)' bucket for the remaining countries,
    expressed as share % of that major's total (stacks sum to 100).
    """
    apc = tidy.load_frame(week, DATA_FILE)
    oecd = tidy.load_frame(week, "oecd.csv")
    c = tidy.load_frame(week, "countries.csv")
    keys = ["source_id", "pub_year", "oa_status"]

    jy = (
        oecd.groupby(keys + ["oecd_major"], as_index=False)
        .size()
        .rename(columns={"size": "n"})
        .sort_values(keys + ["oecd_major", "n"], ascending=[True, True, True, True, False])
    )
    multi = jy.groupby(keys)["oecd_major"].transform("nunique") > 1
    jy_single = jy[~multi].sort_values(keys + ["n"], ascending=[True, True, True, False])
    jy_single = jy_single.groupby(keys, as_index=False).first()

    cc = c.merge(jy_single[keys + ["oecd_major"]], on=keys, how="inner")

    rows = []
    for major, grp in cc.groupby("oecd_major"):
        by_c = grp.groupby("country")["n_dois"].sum().sort_values(ascending=False)
        total = by_c.sum()
        top = by_c.head(top_n)
        for country, n in top.items():
            rows.append({"oecd_major": major, "country": country,
                         "n_dois": n, "share_pct": n / total * 100})
        other_n = total - top.sum()
        if other_n > 0:
            n_other = len(by_c) - len(top)
            rows.append({"oecd_major": major,
                         "country": f"Other ({n_other} countries)",
                         "n_dois": other_n, "share_pct": other_n / total * 100})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- publisher drilldown (0.1)

def _countries_with_revenue(week: str = WEEK) -> pd.DataFrame:
    """countries.csv with parsed numeric revenue per row (lower estimate)."""
    c = tidy.load_frame(week, "countries.csv")
    clean = c["apc_total"].str.replace(r"[$,]", "", regex=True)
    rev = pd.to_numeric(clean, errors="coerce")
    c["_rev"] = rev.fillna(0.0)
    c["_excluded"] = rev.isna()
    return c


def publisher_revenue_by_country(publisher: str, week: str = WEEK, top_n: int = 20) -> pd.DataFrame:
    """Revenue composition by author country for one publisher (all years)."""
    c = _countries_with_revenue(week)
    sub = c[c["parent_publisher"] == publisher]
    if sub.empty:
        raise ValueError(f"Unknown publisher: {publisher}")
    by_c = (
        sub.groupby("country", as_index=False)
        .agg(revenue=("_rev", "sum"), n_dois=("n_dois", "sum"))
        .sort_values("revenue", ascending=False)
    )
    by_c["share_pct"] = by_c["revenue"] / by_c["revenue"].sum() * 100
    return by_c.head(top_n).reset_index(drop=True)


def publisher_revenue_by_journal(publisher: str, week: str = WEEK, top_n: int = 20) -> pd.DataFrame:
    """Top journals comprising one publisher's estimated APC revenue."""
    c = _countries_with_revenue(week)
    sub = c[c["parent_publisher"] == publisher]
    if sub.empty:
        raise ValueError(f"Unknown publisher: {publisher}")

    id_to_title = tidy.load_frame(week, DATA_FILE).drop_duplicates("source_id").set_index("source_id")["source_title"]
    sub = sub.copy()
    sub["journal"] = sub["source_id"].map(id_to_title)

    by_j = (
        sub.groupby("journal", as_index=False)
        .agg(revenue=("_rev", "sum"), n_dois=("n_dois", "sum"),
             excluded_rows=("_excluded", "sum"))
        .sort_values("revenue", ascending=False)
    )
    by_j["share_pct"] = by_j["revenue"] / by_j["revenue"].sum() * 100
    return by_j.head(top_n).reset_index(drop=True)


def publisher_revenue_by_year(publisher: str, week: str = WEEK) -> pd.DataFrame:
    """Revenue trend for one publisher, split gold/hybrid, by year."""
    c = _countries_with_revenue(week)
    sub = c[c["parent_publisher"] == publisher]
    if sub.empty:
        raise ValueError(f"Unknown publisher: {publisher}")
    out = (
        sub.groupby(["pub_year", "oa_status"], as_index=False)
        .agg(revenue=("_rev", "sum"))
        .sort_values(["pub_year", "oa_status"])
    )
    return out


# ---------------------------------------------------------------- 1.0 wizard

def major_overview(major: str, week: str = WEEK) -> dict:
    """
    Step 2 context for the wizard: how big is this major, what does it look
    like? Reuses journals_by_major (association rule: any appearance in
    oecd.csv, multi-field journals included).
    """
    journals = journals_by_major(major, week)
    numeric = journals[journals["avg_apc_lower"] > 0]

    top_publisher = journals["publisher"].value_counts().idxmax()
    top_publisher_n = int((journals["publisher"] == top_publisher).sum())

    return {
        "major": major,
        "n_journals": len(journals),
        "n_numeric": len(numeric),
        "median_apc": float(numeric["avg_apc_lower"].median()) if len(numeric) else None,
        "top_5_by_pubs": journals.nlargest(5, "n_doi")[
            ["journal", "avg_apc_lower", "n_doi", "publisher"]
        ].reset_index(drop=True),
        "top_publisher": top_publisher,
        "top_publisher_n": top_publisher_n,
        "n_multi_field": int((journals["other_majors"] != "").sum()),
    }