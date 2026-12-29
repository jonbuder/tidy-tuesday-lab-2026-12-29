# TidyTuesday Lab

Local-first playground for the weekly [TidyTuesday](https://github.com/rfordatascience/tidytuesday)
datasets. Each week gets its own subfolder under `data/`, and the data explorer
works from local copies only — so once a week is ingested, everything works
offline.

## Run

### Terminal version (Textual TUI) — the primary exploration surface

```
python tui.py
```

On first run, if the week's data files aren't present locally, it asks
whether to download them from GitHub; after that everything runs offline
from `data/<year>/<week>/`. Main menu: **1. Dataset** (browse files and
data dictionaries) and **2. Reports** (the dataset's analyses: publisher
revenue drilldown, APC trend, discipline distribution, most/least
expensive journals, the major wizard, journal histogram, field averages,
distribution pie, by-year table, author geography). Visual summaries only —
no heavy tables or raw-data downloads.

### Browser version (Streamlit)

```
streamlit run app.py
```

(or double-click `launch.bat`)

## Layout

```
tidy_tuesday/
  tui.py            <- Textual TUI (primary surface)
  app.py            <- Streamlit app: Home / Ingest / Explorer
  launch.bat        <- convenience launcher for the Streamlit app
  README.md
  core/
    tidy.py         <- shared logic: week folders, download, loading, dictionaries
    projects/
      oa_pricing.py <- this week's report logic (2026-12-29 open-access APC)
  data/
    2026/
      2026-12-29/   <- one subfolder per week (gitignored; re-downloadable)
        apc.csv
        countries.csv
        oecd.csv
        _data_dictionary_*.csv
        _ingest_info.txt
```

## Workflow

1. **Ingest a week** — enter a Tuesday date (e.g. `2026-12-29`); the app or
   TUI downloads that week's CSV/parquet files from the tidyTuesday GitHub
   repo into `data/<year>/<date>/`. Needs internet, once per week.
2. **Explore** — TUI: Dataset browser + Reports menu. Streamlit: pick a
   week + file for summary stats, head/tail/describe, plots, CSV download.
   Reads only local files.

## Dependencies

Python 3.11+ (developed on 3.15). Required: `pandas`, `textual`, `requests`.
Optional: `streamlit` + `altair` + `streamlit-aggrid` for the browser app,
`pyarrow` for parquet files, `openpyxl` for xlsx.

```
pip install pandas textual requests
```

Note: `streamlit` may not be on your PATH — use `python -m streamlit run app.py`
(or the included `launch.bat`).