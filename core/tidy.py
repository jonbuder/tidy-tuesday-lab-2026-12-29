"""
Shared logic for the TidyTuesday workspace.

Handles:
  - week folder layout under tidy_tuesday/data/<YYYY>/<YYYY-MM-DD>/
  - ingesting (downloading) a week's dataset from GitHub (needs internet, once)
  - loading local copies afterwards (fully offline)

Folder layout convention:
    tidy_tuesday/
      app.py            <- streamlit menu app
      core/             <- shared logic (this package)
      data/
        2026/
          2026-12-29/
            apc.csv
            countries.csv
            oecd.csv
            ...
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

try:
    import requests
except ImportError:  # offline-only environments: downloads disabled, loading still works
    requests = None

# ---------------------------------------------------------------- paths

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent   # .../tidy_tuesday
DATA_ROOT = WORKSPACE_ROOT / "data"

GITHUB_RAW_BASE = "https://raw.githubusercontent.com/rfordatascience/tidytuesday/main/data"

# Fallback listing of dataset files for a week, used when GitHub's directory
# API can't be reached. The last entry is the dataset named after its date,
# which always exists (minus extension).
FALLBACK_NAMES = ["apc", "countries", "oecd"]

# TidyTuesday is published on Tuesdays.
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


# ---------------------------------------------------------------- week helpers

def is_valid_date(text: str) -> bool:
    """True if text looks like YYYY-MM-DD and is an actual Tuesday."""
    if not _DATE_RE.match(text or ""):
        return False
    try:
        return date.fromisoformat(text).weekday() == 1
    except ValueError:
        return False


def most_recent_tuesday(today: date | None = None) -> date:
    """The most recent Tuesday (today counts if today is Tuesday)."""
    today = today or date.today()
    return today - timedelta(days=(today.weekday() - 1) % 7)


def week_dir(week: str) -> Path:
    """.../data/<year>/<week>  e.g. data/2026/2026-12-29"""
    return DATA_ROOT / week[:4] / week


def list_ingested_weeks() -> list[str]:
    """Weeks already downloaded locally, newest first."""
    weeks = []
    if DATA_ROOT.is_dir():
        for year_dir in sorted(DATA_ROOT.iterdir()):
            if not year_dir.is_dir() or not year_dir.name.isdigit():
                continue
            for d in sorted(year_dir.iterdir()):
                if d.is_dir() and _DATE_RE.match(d.name) and any(d.iterdir()):
                    weeks.append(d.name)
    return sorted(weeks, reverse=True)


def local_files(week: str) -> list[Path]:
    """Data files present locally for a week (sorted)."""
    d = week_dir(week)
    if not d.is_dir():
        return []
    return sorted(
        p for p in d.iterdir()
        if p.suffix.lower() in {".csv", ".parquet", ".json", ".xlsx"}
    )


def is_ingested(week: str) -> bool:
    return bool(local_files(week))


# ---------------------------------------------------------------- ingest

def _file_listing_from_github(week: str) -> list[str] | None:
    """Ask GitHub's API for the file names in the week's folder. Returns None
    on any network/API failure so the caller can fall back."""
    if requests is None:
        return None
    url = f"https://api.github.com/repos/rfordatascience/tidytuesday/contents/data/{week[:4]}/{week}"
    try:
        resp = requests.get(url, timeout=10, headers={"User-Agent": "tidy-tuesday-local"})
        if resp.status_code != 200:
            return None
        items = resp.json()
        names = [
            it["name"] for it in items
            if it.get("type") == "file"
            and Path(it["name"]).suffix.lower() in {".csv", ".parquet", ".json", ".xlsx"}
        ]
        return names or None
    except Exception:
        return None


def _raw_url(week: str, filename: str) -> str:
    return f"{GITHUB_RAW_BASE}/{week[:4]}/{week}/{filename}"


def download_week(week: str, force: bool = False) -> list[str]:
    """
    Download all data files for `week` into the local week folder.
    Returns the names of files that were saved. Raises RuntimeError on failure.
    """
    if requests is None:
        raise RuntimeError("the 'requests' package is not installed — cannot download")
    if not is_valid_date(week):
        raise ValueError(f"'{week}' is not a valid YYYY-MM-DD Tuesday date")

    out_dir = week_dir(week)

    names = _file_listing_from_github(week)
    if names is None:
        # Fall back: try the known names + the date-named dataset.
        names = FALLBACK_NAMES + [week]
        api_ok = False
    else:
        api_ok = True

    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    errors: list[str] = []

    for name in names:
        # Avoid re-downloading duplicates already present with same stem
        target = out_dir / name
        if target.exists() and not force:
            saved.append(name)
            continue

        url = _raw_url(week, name)
        try:
            resp = requests.get(url, timeout=30)
        except requests.RequestException as exc:
            errors.append(f"{name}: network error ({exc})")
            continue

        if resp.status_code != 200:
            errors.append(f"{name}: HTTP {resp.status_code}")
            continue

        # If the raw URL serves an HTML page instead of data, skip it
        content_type = resp.headers.get("Content-Type", "")
        if "text/html" in content_type:
            errors.append(f"{name}: got HTML instead of data (skipped)")
            continue

        target.write_bytes(resp.content)
        saved.append(name)

    # The date-named file almost always exists; if even that failed, we're offline.
    date_named_ok = (out_dir / f"{week}.csv").exists() or (out_dir / f"{week}.parquet").exists()

    if not saved:
        raise RuntimeError(
            f"Nothing could be downloaded for {week}.\n"
            + "\n".join(errors)
            + ("\n\nYou appear to be offline. Connect to the internet once to ingest this week."
               if not api_ok and not date_named_ok else "")
        )

    # Save a small manifest so we know what came from where
    manifest = out_dir / "_ingest_info.txt"
    manifest.write_text(
        f"week: {week}\ningested_at: {datetime.now().isoformat(timespec='seconds')}\n"
        f"files: {', '.join(sorted(saved))}\n",
        encoding="utf-8",
    )
    return saved


# ---------------------------------------------------------------- loading

def read_any(path: Path) -> pd.DataFrame:
    """Read csv / parquet / json / xlsx into a DataFrame, offline."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix == ".parquet":
        return pd.read_parquet(path)
    if suffix == ".json":
        return pd.read_json(path)
    if suffix == ".xlsx":
        return pd.read_excel(path)
    raise ValueError(f"Unsupported file type: {suffix}")


def load_frame(week: str, filename: str) -> pd.DataFrame:
    """Load one local file for a week. Offline-only: no fallback to network."""
    path = week_dir(week) / filename
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist — ingest this week first")
    return read_any(path)


def df_summary(df: pd.DataFrame) -> dict:
    """Quick summary stats for the explorer."""
    return {
        "rows": len(df),
        "columns": len(df.columns),
        "memory_mb": round(df.memory_usage(deep=True).sum() / 1e6, 2),
        "numeric_cols": int(df.select_dtypes("number").shape[1]),
        "object_cols": int(df.select_dtypes("object").shape[1]),
        "null_cells": int(df.isna().sum().sum()),
    }


def sample_csv(df: pd.DataFrame, max_rows: int = 5000) -> bytes:
    """CSV bytes of the (possibly filtered) frame for download."""
    buf = io.StringIO()
    df.head(max_rows).to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8")


def describe_week(week: str) -> str:
    """Human-readable description of what's on disk for a week."""
    if not week:
        return "No week selected."
    files = local_files(week)
    if not files:
        return f"{week}: not ingested yet (no local files)."
    total_kb = sum(p.stat().st_size for p in files) / 1024
    return f"{week}: {len(files)} file(s), {total_kb:.0f} KB on disk"


# ---------------------------------------------------------------- data dictionaries

# Data dictionaries are optional and per-week/per-file: different weeks have
# completely different schemas. Convention: a file named
#   _data_dictionary_<stem>.csv   (variable,class,description)
# in the week folder documents <stem>.csv.

DICTIONARY_PREFIX = "_data_dictionary_"


def dictionary_path(week: str, filename: str) -> Path | None:
    """Path to the dictionary for a data file, if one exists."""
    candidate = week_dir(week) / f"{DICTIONARY_PREFIX}{Path(filename).stem}.csv"
    return candidate if candidate.exists() else None


def list_dictionaries(week: str) -> list[str]:
    """Names of data files that have a dictionary attached."""
    d = week_dir(week)
    if not d.is_dir():
        return []
    return sorted(
        p.name[len(DICTIONARY_PREFIX):].rsplit(".csv", 1)[0] + ".csv"
        for p in d.glob(f"{DICTIONARY_PREFIX}*.csv")
    )


def load_dictionary(week: str, filename: str) -> pd.DataFrame | None:
    """Read the dictionary for a data file (offline), or None."""
    path = dictionary_path(week, filename)
    if path is None:
        return None
    return pd.read_csv(path)


def save_dictionary(week: str, csv_text: str) -> tuple[str, int]:
    """
    Save a pasted data dictionary (variable,class,description rows) into the
    week folder as _data_dictionary.csv. Returns (stem, n_rows).
    Raises ValueError if the text doesn't look like a valid dictionary.
    """
    try:
        df = pd.read_csv(io.StringIO(csv_text))
    except Exception as exc:
        raise ValueError(f"Could not parse as CSV: {exc}") from exc

    cols = {c.strip().lower(): c for c in df.columns}
    if "variable" not in cols or "description" not in cols:
        raise ValueError(
            "Dictionary must have at least 'variable' and 'description' columns "
            f"(found: {list(df.columns)})"
        )

    week_dir(week).mkdir(parents=True, exist_ok=True)

    # Which data file does this document? Try to match column names against
    # the downloaded files; fall back to the shared name.
    stem = "shared"
    if local_files(week):
        dict_cols = {str(df.iloc[i][cols["variable"]]).strip() for i in range(len(df))}
        best = None
        for f in local_files(week):
            try:
                data_cols = set(read_any(f).columns)
            except Exception:
                continue
            overlap = len(dict_cols & data_cols)
            if best is None or overlap > best[1]:
                best = (f.stem, overlap)
        if best and best[1] > 0:
            stem = best[0]

    target = week_dir(week) / f"{DICTIONARY_PREFIX}{stem}.csv"
    df.to_csv(target, index=False)
    return stem, len(df)