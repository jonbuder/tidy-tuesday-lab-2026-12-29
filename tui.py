"""
TidyTuesday Lab — Textual TUI (terminal, no browser).

Run with:
    python tui.py

Explores the Open-Access Pricing (2026-12-29) dataset offline from local
copies in data/<year>/<week>/. On first run (dataset missing) the user is
asked whether to download the files from GitHub; afterwards everything
works offline.

Menus (numbered 0.1-3.2 to match the companion browser app's sections):
    0.1  Publisher revenue drilldown        (gold vs hybrid, country/journal/year tabs)
    0.2  APC trend 2015-2018                (mean/median by year, gold/hybrid split)
    0.3  Discipline distribution            (mean/median/quartiles by OECD major)
    0.4  Most & least expensive journals    (consolidated table)
    1.0  Wizard: pub count & avg cost by major
    1.1  Journal APC distribution (histogram)
    2.1  Field-level APC averages + assumptions
    2.2  Journal distribution pie (ascii)
    2.3  APC averages by major and year
    2.4  Author geography by OECD major

Keys:
    up/down    move selection / cursor through rows
    left/right switch tabs or toggle options
    enter      select / drill in
    pageup/pagedown  cycle between reports from anywhere
    escape     back one level
    m          main menu
    q          quit
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.reactive import reactive
from textual.widgets import (
    Footer,
    Header,
    Label,
    OptionList,
    Static,
    TabbedContent,
    TabPane,
)
from textual.widgets.option_list import Option

from core import tidy
from core.projects import oa_pricing

WEEK = oa_pricing.WEEK
GOLD_COLOR = "#d4a017"
HYBRID_COLOR = "#4a7ebb"
BAR_COLOR = "#4a7ebb"
PIE_COLORS = ["#4a7ebb", "#d4a017", "#7fb069", "#c0392b", "#8e44ad", "#16a085", "#e67e22"]


# ---------------------------------------------------------------- formatting

def fmt_money(v: float) -> str:
    """Compact money: 589190194 -> $589.2M"""
    if v is None or pd.isna(v):
        return "n/a"
    abs_v = abs(v)
    if abs_v >= 1e9:
        return f"${v / 1e9:,.2f}B"
    if abs_v >= 1e6:
        return f"${v / 1e6:,.1f}M"
    if abs_v >= 1e3:
        return f"${v / 1e3:,.1f}K"
    return f"${v:,.0f}"


def truncate(text: str, limit: int = 70) -> str:
    """Shorten long journal names with a trailing ellipsis.
    Textual markup codes ([b], [#ff0000], ...) don't count toward the limit
    and are preserved untouched."""
    text = str(text)
    if len(text) <= limit:
        return text
    out, i, plain = [], 0, 0
    while i < len(text) and plain < limit - 3:
        if text[i] == "[" and "]" in text[i:]:
            j = text.index("]", i)
            out.append(text[i:j + 1])
            i = j + 1
            continue
        out.append(text[i])
        plain += 1
        i += 1
    return "".join(out).rstrip() + "..."


def _wrap_text(text: str, width: int) -> list[str]:
    """Word-wrap plain text into lines no longer than width characters."""
    text = str(text)
    if not text:
        return [""]
    lines, cur = [], ""
    for word in text.split():
        # hard-split words longer than the width
        while len(word) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:width])
            word = word[width:]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= width:
            cur += " " + word
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def share_bar(gold_pct: float, width: int = 20) -> str:
    """Small ascii bar: gold portion in gold color, rest hybrid blue."""
    gold_chars = int(round(gold_pct / 100 * width))
    gold_chars = max(0, min(width, gold_chars))
    return (
        f"[{GOLD_COLOR}]{'█' * gold_chars}[/]"
        f"[{HYBRID_COLOR}]{'█' * (width - gold_chars)}[/]"
    )


def country_code(country: str) -> str:
    """Two-letter ISO country code prefix for a country name, e.g.
    "(US) United States". Plain ASCII, renders in every console;
    TUI_CODES=0 disables the prefix entirely."""
    code = _COUNTRY_CODES.get(str(country).strip().lower())
    if not code or _CODES_DISABLED:
        return ""
    return f"({code})"


# Set TUI_CODES=0 to hide the country-code prefixes.
import os as _os
_CODES_DISABLED = _os.environ.get("TUI_CODES", "").strip().lower() in ("0", "n", "no", "false")


def _country_color(country: str) -> str:
    """Stable color for a country across all views: keyed by the country's
    global publication rank (from countries.csv), so the same country always
    gets the same palette color regardless of which OECD major it appears in.
    Unknown countries fall back to hashing their name."""
    rank = _COUNTRY_RANKS.get(str(country).strip())
    if rank is None:
        # fallback: deterministic hash so repeats still agree
        rank = sum(ord(c) for c in str(country)) 
    return PIE_COLORS[rank % len(PIE_COLORS)]


def _build_country_ranks() -> dict:
    """Map country name -> global publication rank (0 = most publications)."""
    try:
        c = tidy.load_frame(oa_pricing.WEEK, "countries.csv")
        totals = c.groupby("country")["n_dois"].sum().sort_values(ascending=False)
        return {name: i for i, name in enumerate(totals.index)}
    except Exception:
        return {}


_COUNTRY_RANKS = _build_country_ranks()


# Common countries in this dataset -> ISO 3166-1 alpha-2
_COUNTRY_CODES = {
    "united states": "US", "china": "CN", "united kingdom": "GB", "germany": "DE",
    "japan": "JP", "netherlands": "NL", "italy": "IT", "south korea": "KR",
    "canada": "CA", "australia": "AU", "france": "FR", "spain": "ES", "india": "IN",
    "brazil": "BR", "taiwan": "TW", "switzerland": "CH", "belgium": "BE", "poland": "PL",
    "russia": "RU", "turkey": "TR", "israel": "IL", "singapore": "SG", "sweden": "SE",
    "norway": "NO", "denmark": "DK", "finland": "FI", "ireland": "IE", "austria": "AT",
    "portugal": "PT", "greece": "GR", "mexico": "MX", "argentina": "AR", "chile": "CL",
    "south africa": "ZA", "new zealand": "NZ", "iran": "IR", "egypt": "EG",
    "nigeria": "NG", "pakistan": "PK", "thailand": "TH", "malaysia": "MY",
    "indonesia": "ID", "vietnam": "VN", "philippines": "PH", "ukraine": "UA",
    "czech republic": "CZ", "hungary": "HU", "romania": "RO", "scotland": "GB",
    "wales": "GB", "england": "GB", "hong kong": "HK", "saudi arabia": "SA",
    "united arab emirates": "AE", "qatar": "QA",
    "colombia": "CO", "peru": "PE", "kuwait": "KW", "oman": "OM", "bahrain": "BH",
    "jordan": "JO", "lebanon": "LB", "iraq": "IQ", "ethiopia": "ET", "ghana": "GH",
    "kenya": "KE", "tanzania": "TZ", "uganda": "UG", "sudan": "SD", "morocco": "MA",
    "tunisia": "TN", "algeria": "DZ", "venezuela": "VE", "ecuador": "EC", "uruguay": "UY",
    "bolivia": "BO", "paraguay": "PY", "costa rica": "CR", "panama": "PA", "cuba": "CU",
    "bangladesh": "BD", "sri lanka": "LK", "nepal": "NP", "myanmar": "MM", "cambodia": "KH",
    "laos": "LA", "mongolia": "MN", "kazakhstan": "KZ", "uzbekistan": "UZ", "georgia": "GE",
    "armenia": "AM", "azerbaijan": "AZ", "belarus": "BY", "lithuania": "LT", "latvia": "LV",
    "estonia": "EE", "slovakia": "SK", "slovenia": "SI", "croatia": "HR", "serbia": "RS",
    "bulgaria": "BG", "albania": "AL", "iceland": "IS", "luxembourg": "LU", "cyprus": "CY",
    "malta": "MT", "jamaica": "JM", "trinidad": "TT", "dominican republic": "DO",
    "cameroon": "CM", "malawi": "MW", "zambia": "ZM", "burkina faso": "BF",
    "zimbabwe": "ZW", "palestine": "PS", "senegal": "SN", "mozambique": "MZ",
    "benin": "BJ", "congo-kinshasa": "CD", "rwanda": "RW", "ivory coast": "CI",
    "syria": "SY", "madagascar": "MG", "botswana": "BW", "gambia": "GM", "mali": "ML",
    "north macedonia": "MK", "trinidad and tobago": "TT", "congo-brazzaville": "CG",
    "sierra leone": "SL", "gabon": "GA", "bosnia and herzegovina": "BA", "namibia": "NA",
    "brunei": "BN", "yemen": "YE", "greenland": "GL", "niger": "NE", "guatemala": "GT",
    "papua new guinea": "PG", "chad": "TD", "somalia": "SO", "liberia": "LR", "togo": "TG",
    "eritrea": "ER", "burundi": "BI", "angola": "AO", "guinea": "GN",
}


def bar_line(label: str, value: float, max_v: float, width: int = 38,
             value_fmt=fmt_money, color: str = BAR_COLOR, cursor: bool = False) -> str:
    """One 'label  ████ value' row, optionally highlighted as cursor row."""
    bar_len = int(round(value / (max_v or 1) * width))
    row = f"{label}  [{color}]{'█' * bar_len}[/] {value_fmt(value)}"
    if cursor:
        row = f"[reverse]{row}[/]"
    return row


def pie_ascii(counts: dict[str, int], width: int = 44) -> str:
    """Horizontal proportional ascii 'pie': one bar per slice, sized by count,
    each slice in its own color (name + bar), with counts and percentages."""
    total = sum(counts.values()) or 1
    lines = []
    for i, (name, count) in enumerate(counts.items()):
        color = PIE_COLORS[i % len(PIE_COLORS)]
        bar_len = int(round(count / total * width))
        pct = count / total * 100
        lines.append(
            f"[{color}]{name:<34} {'█' * bar_len}[/] {count:>6,} ({pct:.1f}%)"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- startup ingest prompt

def ensure_dataset() -> bool:
    """
    If the week's data files are missing locally, ask the user (console prompt)
    whether to download them from GitHub. Returns True when data is available.
    """
    if tidy.is_ingested(WEEK):
        return True

    print(f"TidyTuesday dataset {WEEK} is not present locally.")
    print(f"Expected files in: {tidy.week_dir(WEEK)}")
    try:
        answer = input("Download the dataset files from GitHub now? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer in ("y", "yes"):
        try:
            saved = tidy.download_week(WEEK)
            print(f"Saved {len(saved)} file(s): {', '.join(saved)}")
            return True
        except (RuntimeError, ValueError) as exc:
            print(f"Download failed: {exc}")
            print("You can ingest the week later via the companion app's Ingest page.")
            return False
    print("Aborted — no local data to explore.")
    return False


# ---------------------------------------------------------------- 0.1 publisher drilldown

class PublisherList(OptionList):
    """The 0.1 entry screen: pick a publisher."""

    CAN_FOCUS = True

    def __init__(self, on_select=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._on_select = on_select
        rev = oa_pricing.publisher_revenue()
        for _, r in rev.iterrows():
            self.add_option(
                Option(
                    f"{r['parent_publisher']:<16} {fmt_money(r['total']):>9}   "
                    f"{share_bar(r['gold_share_pct'])} {r['gold_share_pct']:.0f}% gold",
                    id=r["parent_publisher"],
                )
            )

    def on_key(self, event) -> None:
        # handle Enter locally: the bubbled OptionSelected message can be
        # unreliable depending on mount timing, so act on the key directly
        if event.key == "enter" and self.highlighted is not None:
            option = self.get_option_at_index(self.highlighted)
            if option and option.id and self._on_select:
                event.stop()
                self._on_select(option.id)


class DrilldownView(Vertical):
    """Tabbed drilldown for one publisher.

    ←/→ switch tabs; ↑/↓ cycle through publishers (re-opening the
    drilldown for the next/previous one); Esc goes back to the
    publisher list.
    """

    DEFAULT_CSS = """
    DrilldownView { height: 1fr; }
    DrilldownView Static { padding: 0 1; }
    """

    publisher: reactive[str] = reactive("")

    # pane id -> (static id, base text, rows); order defines ←/→ traversal
    PANE_ORDER = ["by_country", "by_journal", "by_year"]
    _panels: dict = {}

    def __init__(self, publisher: str, on_cycle=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.publisher = publisher
        self._on_cycle = on_cycle
        self.can_focus = True

    def compose(self) -> ComposeResult:
        with TabbedContent(id="tabs"):
            with TabPane("By country", id="by_country"):
                yield Static(id="by_country_static", classes="chart")
            with TabPane("By journal", id="by_journal"):
                yield Static(id="by_journal_static", classes="chart")
            with TabPane("By year", id="by_year"):
                yield Static(id="by_year_static", classes="chart")
        yield Label(
            "←/→ switch tabs · ↑/↓ cycle publishers · Esc back to publisher list",
            id="hint",
        )

    def on_mount(self) -> None:
        self.refresh_panels()
        self.focus()

    # ---- panel rendering with row cursor

    def refresh_panels(self) -> None:
        pub = self.publisher
        self._panels = {}

        # --- by country
        by_c = oa_pricing.publisher_revenue_by_country(pub)
        rows = [
            (f"{country_code(r['country'])} {r['country']}".strip(), r["revenue"])
            for _, r in by_c.iterrows()
        ]
        base = (
            f"[b]{pub}[/] — revenue by author country (top {len(rows)})\n"
            f"Shown total: {fmt_money(by_c['revenue'].sum())}  ·  "
            f"top country share: {by_c.iloc[0]['share_pct']:.1f}%\n"
        )
        self._panels["by_country"] = ("#by_country_static", base, rows)

        # --- by journal
        by_j = oa_pricing.publisher_revenue_by_journal(pub)
        rows = [(r["journal"], r["revenue"]) for _, r in by_j.iterrows()]
        base = (
            f"[b]{pub}[/] — revenue by journal (top {len(rows)})\n"
            f"Note: revenue is the LOWER estimate; 'per page' pricing counts as $0.\n"
        )
        self._panels["by_journal"] = ("#by_journal_static", base, rows)

        # --- by year (gold vs hybrid) — stored as plain rows for the cursor;
        # rendered specially because of the two-color stacked bars
        by_y = oa_pricing.publisher_revenue_by_year(pub)
        pivot = by_y.pivot(index="pub_year", columns="oa_status", values="revenue").fillna(0)
        year_rows = []
        for year, r in pivot.iterrows():
            total_y = r.get("gold", 0) + r.get("hybrid", 0)
            year_rows.append((
                f"{year}  gold {fmt_money(r.get('gold', 0))} / hybrid {fmt_money(r.get('hybrid', 0))}",
                total_y,
            ))
        base = f"[b]{pub}[/] — revenue by year (gold vs hybrid)\n"
        self._panels["by_year"] = ("#by_year_static", base, year_rows)

        self._render_active()

    def _render_active(self) -> None:
        tabs = self.query_one("#tabs", TabbedContent)
        static_id, base, rows = self._panels.get(tabs.active, (None, "", []))
        if static_id is None:
            return
        static = self.query_one(static_id, Static)

        if tabs.active == "by_year":
            # special two-color rendering
            by_y = oa_pricing.publisher_revenue_by_year(self.publisher)
            pivot = by_y.pivot(index="pub_year", columns="oa_status", values="revenue").fillna(0)
            max_v = pivot.max().max() or 1
            lines = [base]
            for year, r in pivot.iterrows():
                g = int(r.get("gold", 0) / max_v * 30)
                h = int(r.get("hybrid", 0) / max_v * 30)
                total_y = r.get("gold", 0) + r.get("hybrid", 0)
                lines.append(
                    f"{year}  [{GOLD_COLOR}]{'█' * g}[/][{HYBRID_COLOR}]{'█' * h}[/]  "
                    f"{fmt_money(total_y)}  (gold {fmt_money(r.get('gold', 0))} / hybrid {fmt_money(r.get('hybrid', 0))})"
                )
            lines.append(f"\n[{GOLD_COLOR}]█[/] gold   [{HYBRID_COLOR}]█[/] hybrid")
            static.update("\n".join(lines))
            return

        if tabs.active == "by_journal":
            # two lines per journal: name on its own line (never truncated,
            # long titles used to wreck the column alignment), then the
            # bar + revenue on the next
            max_v = max(v for _, v in rows) or 1
            lines = [base]
            for lbl, v in rows:
                bar = "█" * int(round(v / max_v * 38))
                lines.append(f"[b]{lbl}[/]")
                lines.append(f"  [{BAR_COLOR}]{bar}[/] {fmt_money(v)}")
            static.update("\n".join(lines))
            return

        # generic bar rendering
        if not rows:
            static.update(base)
            return
        max_v = max(v for _, v in rows) or 1
        label_w = min(max(len(lbl) for lbl, _ in rows), 40)
        lines = [base]
        for i, (lbl, v) in enumerate(rows):
            color = PIE_COLORS[i % len(PIE_COLORS)]
            bar = "█" * int(round(v / max_v * 38))
            pad = " " * max(0, label_w - len(lbl))
            lines.append(f"{lbl}{pad}  [{color}]{bar}[/] {fmt_money(v)}")
        static.update("\n".join(lines))

    def on_key(self, event) -> None:
        tabs = self.query_one("#tabs", TabbedContent)

        if event.key in ("left", "right"):
            # horizontal tab navigation (wrap-around)
            order = self.PANE_ORDER
            try:
                idx = order.index(tabs.active)
            except ValueError:
                idx = 0
            tabs.active = order[(idx + (-1 if event.key == "left" else 1)) % len(order)]
            self._render_active()
            event.stop()
        elif event.key in ("up", "down"):
            # cycle through publishers
            event.stop()
            if self._on_cycle:
                self._on_cycle(-1 if event.key == "up" else 1)
        elif event.key == "escape":
            event.stop()
            self.app.action_back()


# ---------------------------------------------------------------- 0.2 APC trend

class TrendView(Vertical):
    """0.2: how APCs changed 2015-2018, mean/median, all/gold/hybrid."""

    CAN_FOCUS = True

    DEFAULT_CSS = """
    TrendView { height: 1fr; }
    TrendView Static { padding: 0 2; }
    """

    def compose(self) -> ComposeResult:
        yield Static(id="trend_body")

    def on_mount(self) -> None:
        self.focus()
        trend = oa_pricing.apc_trend()

        lines = [
            "[b]0.2 How have APCs changed over 2015–2018?[/]\n",
            "[dim]Mean APC (lower estimate), numeric values only, per year.[/]\n\n",
        ]
        # scale bars to the largest mean across all series
        max_mean = trend["mean"].max() or 1
        for status, color in (("all", "#aaaaaa"), ("gold", GOLD_COLOR), ("hybrid", HYBRID_COLOR)):
            sub = trend[trend["oa_status"] == status]
            lines.append(f"[b]{status}[/]\n")
            for _, r in sub.iterrows():
                bar = "█" * int(round(r["mean"] / max_mean * 40))
                lines.append(
                    f"  {int(r['pub_year'])}  [{color}]{bar}[/]  mean {fmt_money(r['mean'])}  "
                    f"median {fmt_money(r['median'])}  (n={int(r['n']):,})"
                )
            lines.append("")
        lines.append(
            "[dim]Overall APCs are roughly flat; hybrid creeps up while gold drifts down. "
            "Median is pinned near $3,000 most years.[/]"
        )
        self.query_one("#trend_body", Static).update("\n".join(lines))

    def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.app.action_back()


# ---------------------------------------------------------------- 0.3 discipline distribution

class DisciplineView(Vertical):
    """0.3: which disciplines pay the most (median/quartiles/mean by major)."""

    CAN_FOCUS = True

    DEFAULT_CSS = """
    DisciplineView { height: 1fr; }
    DisciplineView Static { padding: 0 2; }
    """

    def compose(self) -> ComposeResult:
        yield Static(id="disc_body")

    def on_mount(self) -> None:
        self.focus()
        disc = oa_pricing.discipline_distribution()
        max_mean = disc["mean"].max() or 1

        lines = [
            "[b]0.3 Which disciplines pay the most to publish open access?[/]\n",
            "[dim]Mean APC (lower), single-discipline journal-years. Median and IQR in brackets.[/]\n\n",
        ]
        for i, (_, r) in enumerate(disc.iterrows()):
            color = PIE_COLORS[i % len(PIE_COLORS)]
            bar = "█" * int(round(r["mean"] / max_mean * 36))
            lines.append(
                f"[{color}]█[/] {r['oecd_major']:<30} [{color}]{bar}[/] {fmt_money(r['mean'])}  "
                f"[dim](median {fmt_money(r['median'])}, IQR {fmt_money(r['q25'])}–{fmt_money(r['q75'])}, n={int(r['n']):,})[/]"
            )
        lines.append(
            "\n[dim]Differences between disciplines are small compared with differences "
            "between journals within a field (see 3.1/3.2).[/]"
        )
        self.query_one("#disc_body", Static).update("\n".join(lines))

    def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.app.action_back()


# ---------------------------------------------------------------- 1.0 major wizard

class MajorWizard(Vertical):
    """1.0 wizard: 'What was the publication count and average cost of
    journals for my OECD major?'

    Steps:
      1. pick an OECD major
      2. major overview (size, median APC, top 5 by publications)
      3. choose sort order (price or pub count, asc/desc)
      4. pick a journal from the sorted list
      5. journal profile: price, volume, author-country mix
    """

    DEFAULT_CSS = """
    MajorWizard { height: 1fr; }
    MajorWizard Static { padding: 0 2; }
    MajorWizard .step_list { height: 10; margin: 0 2; border: round $primary; }
    MajorWizard .step_list_many { height: 16; margin: 0 2; border: round $primary; }
    """

    CAN_FOCUS = True

    HEADING = "[b]1.0 What was the publication count and average cost of journals for my OECD major?[/]"

    SORT_OPTIONS = [
        ("price_asc", "Price — cheapest first"),
        ("price_desc", "Price — most expensive first"),
        ("pubs_asc", "Publication count — fewest first"),
        ("pubs_desc", "Publication count — most first"),
    ]
    DEFAULT_SORT = "pubs_desc"  # most publications first

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.can_focus = True

    step: reactive[int] = reactive(1)
    major: reactive[str] = reactive("")
    journal: reactive[str] = reactive("")
    sort_key: reactive[str] = reactive(DEFAULT_SORT)

    def compose(self) -> ComposeResult:
        yield Static(id="wizard_body")

    def on_mount(self) -> None:
        self.show_major_step()

    # ---- step 1: pick major
    def show_major_step(self) -> None:
        self.step = 1
        body = self.query_one("#wizard_body", Static)
        majors = self._majors()
        lines = [
            f"{self.HEADING}\n",
            "[b]Step 1 of 5[/] — choose your field (select below):\n",
        ]
        body.update("\n".join(lines))

        # build the option list inline
        for old in list(self.query("#major_list")):
            old.remove()
        lst = OptionList(id="major_list", classes="step_list")
        for m in majors:
            lst.add_option(Option(m, id=m))
        self.mount(lst)
        lst.focus()

    # ---- step 2: major overview
    def show_overview_step(self, major: str) -> None:
        self.step = 2
        self.major = major
        ov = oa_pricing.major_overview(major)

        lines = [
            f"{self.HEADING}\n",
            f"[b]Step 2 of 5[/] — [b]{major}[/] overview\n",
            f"  Journals associated: [b]{ov['n_journals']:,}[/] "
            f"({ov['n_multi_field']:,} also appear in other fields)\n",
        ]
        if ov["median_apc"] is not None:
            lines.append(f"  Median avg APC (numeric journals): [b]{fmt_money(ov['median_apc'])}[/]\n")
        lines.append(f"  Most common publisher: [b]{ov['top_publisher']}[/] ({ov['top_publisher_n']:,} journals)\n")
        lines.append("\n[b]Top 5 by publication count:[/]\n")
        lines.append(
            f"  {'Pubs':>7}  {'APC':>8}  {'Journal':<60}  Publisher"
        )
        lines.append(f"  {'-' * 7}  {'-' * 8}  {'-' * 60}  {'-' * 16}")
        for _, r in ov["top_5_by_pubs"].iterrows():
            lines.append(
                f"  {int(r['n_doi']):>7,}  {fmt_money(r['avg_apc_lower']):>8}  "
                f"{truncate(r['journal'], 60):<60}  {r['publisher']}"
            )
        lines.append("\n[dim]Enter: journal list (most pubs first, press s to sort) · "
                     "Esc: back to major list[/]")

        self._clear_lists()
        self.query_one("#wizard_body", Static).update("\n".join(lines))

    # ---- step 3: choose sort order
    def show_sort_step(self, major: str) -> None:
        self.step = 3
        body = self.query_one("#wizard_body", Static)
        current = dict(self.SORT_OPTIONS).get(self.sort_key, self.sort_key)
        lines = [
            f"{self.HEADING}\n",
            f"[b]Step 3 of 5[/] — sort journals in [b]{major}[/] by\n"
            f"[dim](current: {current})[/]\n",
        ]
        body.update("\n".join(lines))

        self._clear_lists()
        lst = OptionList(id="sort_list", classes="step_list")
        for key, label in self.SORT_OPTIONS:
            marker = "▸ " if key == self.sort_key else "  "
            lst.add_option(Option(f"{marker}{label}", id=key))
        self.mount(lst)
        lst.focus()

    # ---- step 4: browse journals (sorted)
    def show_journal_list_step(self, major: str) -> None:
        self.step = 4
        journals = oa_pricing.journals_by_major(major)
        numeric = journals[journals["avg_apc_lower"] > 0]

        sort_label = dict(self.SORT_OPTIONS).get(self.sort_key, self.sort_key)
        ascending = self.sort_key.endswith("asc")
        col = "avg_apc_lower" if self.sort_key.startswith("price") else "n_doi"
        sorted_journals = numeric.sort_values(col, ascending=ascending)
        self._journal_order = sorted_journals["journal"].tolist()

        lines = [
            f"{self.HEADING}\n",
            f"[b]Step 4 of 5[/] — journals in [b]{major}[/] "
            f"({len(numeric):,} with numeric pricing), sorted: {sort_label}\n",
            "[dim]↑/↓ to browse · Enter on a journal for its profile · "
            "s: change sort order · Esc: back[/]\n",
        ]
        self._clear_lists()
        self.query_one("#wizard_body", Static).update("\n".join(lines))

        lst = OptionList(id="journal_list", classes="step_list_many")
        for _, r in sorted_journals.iterrows():
            label = (
                f"{fmt_money(r['avg_apc_lower']):>8}  {int(r['n_doi']):>7,} pubs  "
                f"{truncate(r['journal'], 60):<60} · {r['publisher']}"
            )
            lst.add_option(Option(label, id=r["journal"]))
        self.mount(lst)
        lst.focus()

    # ---- step 5: journal profile
    def show_journal_step(self, major: str, journal: str) -> None:
        self.step = 5
        self.journal = journal
        profile = oa_pricing.journal_country_profile(journal)

        lines = [
            f"{self.HEADING}\n",
            f"[b]Step 5 of 5[/] — [b][i]{truncate(journal, 70)}[/i][/b] profile\n",
        ]
        apc = profile["avg_apc_lower"]
        lines.append(
            f"  Avg APC (lower, all years): [b]{fmt_money(apc)}[/]\n"
        )
        lines.append(
            f"  Publications (fractionalized): [b]{profile['total_n_dois']:,.0f}[/] across "
            f"[b]{profile['n_countries']}[/] author countries, years {profile['years'][0]}–{profile['years'][-1]}\n"
        )
        lines.append(f"  Top author country: [b]{profile['top_country'] or 'n/a'}[/]\n")
        lines.append("\n[b]Author countries (top 10, by publications):[/]\n")
        top = profile["countries"].head(10)
        rows = [(f"{country_code(r['country'])} {r['country']}".strip(), r["n_dois"])
                for _, r in top.iterrows()]
        if not rows:
            lines.append("  [dim]No author-country records for this journal in countries.csv.[/]")
        else:
            max_v = max(v for _, v in rows) or 1
            label_w = min(max(len(c) for c, _ in rows), 34)
            for i, (country, v) in enumerate(rows):
                color = PIE_COLORS[i % len(PIE_COLORS)]
                bar = "█" * int(round(v / max_v * 35))
                pad = " " * max(0, label_w - len(country))
                lines.append(f"  {country}{pad}  [{color}]{bar}[/] {v:,.0f}")
        lines.append("\n[dim]↑/↓ next/previous journal · Esc: back to journal list[/]")

        self._clear_lists()
        self.query_one("#wizard_body", Static).update("\n".join(lines))

    def _neighbor_journal(self, delta: int) -> None:
        """Move to the previous/next journal in the current sort order."""
        order = getattr(self, "_journal_order", None) or []
        if not order or self.journal not in order:
            return
        idx = (order.index(self.journal) + delta) % len(order)
        self.show_journal_step(self.major, order[idx])

    # ---- helpers
    def _majors(self) -> list[str]:
        return sorted(
            c for c in oa_pricing.oecd_matrix().columns
            if c not in ("source_title", "n_majors", "publisher")
        )

    def _clear_lists(self) -> None:
        # snapshot first: remove() mutates the children list during iteration
        for lst in list(self.query(OptionList)):
            try:
                lst.remove()
            except Exception:
                pass

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if self.step == 1 and event.option_id:
            self.show_overview_step(event.option_id)
        elif self.step == 3 and event.option_id:
            self.sort_key = event.option_id
            self.show_journal_list_step(self.major)
        elif self.step == 4 and event.option_id:
            self.show_journal_step(self.major, event.option_id)

    BINDINGS = [
        Binding("escape", "wizard_back", "Back", show=False, priority=True),
    ]

    def action_wizard_back(self) -> None:
        if self.step == 1:
            # leave the wizard: back to the main menu
            self.app.action_back()
            return
        if self.step == 2:
            self.show_major_step()
        elif self.step == 3:
            self.show_overview_step(self.major)
        elif self.step == 4:
            self.show_overview_step(self.major)
        elif self.step == 5:
            self.show_journal_list_step(self.major)

    def on_key(self, event) -> None:
        # "m" anywhere -> main menu (bindings + direct handling, since
        # OptionList may consume the key before a binding fires)
        if event.key == "m":
            event.stop()
            self.app.action_to_menu()
            return
        # step 2: enter anywhere -> journal list (most pubs first by default)
        if self.step == 2 and event.key == "enter":
            event.stop()
            self.show_journal_list_step(self.major)
        # "s" from step 4 or 5: bring up the sort-order prompt
        elif self.step in (4, 5) and event.key == "s":
            event.stop()
            self.show_sort_step(self.major)
        # step 5: arrows cycle through journal profiles (current sort order)
        elif self.step == 5:
            if event.key == "down":
                event.stop()
                self._neighbor_journal(1)
            elif event.key == "up":
                event.stop()
                self._neighbor_journal(-1)


# ---------------------------------------------------------------- 2.x shared field views

class FieldViewBase(Vertical):
    """Base for the single-static field views (2.1-2.4, 3.1, 3.2)."""

    CAN_FOCUS = True

    DEFAULT_CSS = """
    FieldViewBase { height: 1fr; }
    FieldViewBase Static { padding: 0 2; }
    """

    def compose(self) -> ComposeResult:
        yield Static(id="field_body")

    def on_mount(self) -> None:
        self.focus()
        self.query_one("#field_body", Static).update(self.render_text())

    def render_text(self) -> str:
        raise NotImplementedError

    def on_key(self, event) -> None:
        if event.key == "escape":
            event.stop()
            self.app.action_back()


class FieldAveragesView(FieldViewBase):
    """2.1: field-level APC averages + assumptions note."""

    def render_text(self) -> str:
        t = oa_pricing.field_table()
        stats = t.attrs["stats"]
        max_avg = t["apc_lower_avg"].max() or 1
        lines = [
            "[b]2.1 Field-level APC averages[/]\n",
            "[dim]Single-discipline journal-years only (see assumptions below). "
            "Numeric APCs only.[/]\n\n",
        ]
        for i, (_, r) in enumerate(t.iterrows()):
            color = PIE_COLORS[i % len(PIE_COLORS)]
            bar = "█" * int(round(r["apc_lower_avg"] / max_avg * 30))
            lines.append(
                f"[{color}]{r['oecd_major']:<30}[/] [{color}]{bar}[/] {fmt_money(r['apc_lower_avg'])} / "
                f"{fmt_money(r['apc_upper_avg'])}  [dim](n={int(r['journal_count']):,})[/]"
            )
        lines.append(
            f"\n[b]Assumptions & exclusions:[/]\n"
            f"  · Join on journal + year + OA status; journal-year gets its modal OECD major\n"
            f"  · Journal-YEARS spanning multiple fields are EXCLUDED: "
            f"{stats['journal_years_multi_field']:,} journal-years "
            f"({stats['apc_rows_dropped_multi_field']:,} of {stats['apc_rows']:,} rows)\n"
            f"  · {stats['journal_years_dropped_unmatched']} journal-years have no oecd.csv record\n"
            f"  · Consequence: averages reflect single-discipline journal-years only\n"
        )
        return "\n".join(lines)


class DistributionView(FieldViewBase):
    """2.2: journal distribution by OECD major (ascii pie)."""

    def render_text(self) -> str:
        sy = oa_pricing.single_field_yearly()
        counts = sy["oecd_major"].value_counts()
        lines = [
            "[b]2.2 Journal distribution by OECD major[/] (single-OECD journals)\n",
            pie_ascii(dict(counts)),
            f"\n[dim]{len(sy):,} single-OECD journals total.[/]",
        ]
        return "\n".join(lines)


class ByYearView(FieldViewBase):
    """2.3: APC averages by OECD major and year (compact table)."""

    def render_text(self) -> str:
        t = oa_pricing.single_field_by_year()
        years = sorted({c.split("_")[0] for c in t.columns
                        if c.endswith(("_lower", "_upper", "_count"))})
        totals = {y: int(t[f"{y}_count"].sum()) for y in years}

        header = "OECD major".ljust(29) + "".join(f"{y} (n={totals[y]:,})".rjust(14) for y in years)
        lines = [
            "[b]2.3 APC averages by major and year[/] (single-OECD journals)\n",
            "[dim]Cells = mean lower / mean upper APC. "
            "(n=...) = journals that year across majors.[/]\n",
            header,
            "-" * len(header),
        ]
        for i, (_, r) in enumerate(t.iterrows()):
            color = PIE_COLORS[i % len(PIE_COLORS)]
            row = f"[{color}]{r['oecd_major']:<29}[/]"
            for y in years:
                row += f"{fmt_money(r[f'{y}_lower'])}/{fmt_money(r[f'{y}_upper'])}".rjust(14)
            row += f"  {r['change_lower_pct']:+.0f}%/{r['change_upper_pct']:+.0f}%"
            lines.append(row)
        lines.append(
            "\n[dim]Change % = first vs last year — approximate, not a pure price trend.[/]"
        )
        return "\n".join(lines)


class GeographyView(FieldViewBase):
    """2.4: author geography by OECD major (top 15 + Other per major)."""

    def render_text(self) -> str:
        cmix = oa_pricing.countries_by_major()
        lines = [
            "[b]2.4 Author geography by OECD major[/]\n",
            "[dim]Share of each major's fractionalized publications by author country "
            "(top 15 + Other). Single-discipline journal-years only.[/]\n",
        ]
        for major, grp in cmix.groupby("oecd_major"):
            lines.append(f"[b]{major}[/]")
            top = grp[grp["country"] != grp["country"].str.startswith("Other")].head(5)
            other = grp[grp["country"].str.startswith("Other")]
            max_share = grp["share_pct"].max() or 1
            for _, r in top.iterrows():
                # same country -> same color across all majors (global rank)
                color = _country_color(r["country"])
                country = f"{country_code(r['country'])} {r['country']}".strip()
                bar = "█" * int(round(r["share_pct"] / max_share * 30))
                lines.append(
                    f"  [{color}]█[/] [{color}]{country:<30}[/] [{color}]{bar}[/] {r['share_pct']:.1f}%"
                )
            if len(other):
                lines.append(f"  [dim]{other.iloc[0]['country']}: {other.iloc[0]['share_pct']:.1f}%[/]")
            lines.append("")
        return "\n".join(lines)


class ExtremesTableView(FieldViewBase):
    """0.4: most and least expensive journals, one table page."""

    def render_text(self) -> str:
        e = oa_pricing.extreme_journals()
        top = e["top"]
        bottom = e["bottom"]

        def section(title: str, df, color: str, note: str = "") -> list[str]:
            out = [
                f"\n[b]{title}[/] (avg lower APC, all years, numeric only)\n",
                f"  [{'#aaaaaa'}]{'#':<3} {'Journal':<46} {'Avg APC':>8}  {'Publisher':<16} Majors[/]",
                f"  [dim]{'-' * 88}[/]",
            ]
            for i, (_, r) in enumerate(df.iterrows(), 1):
                pub = truncate(str(r["publisher"]), 16)
                majors = truncate(str(r["oecd_majors"]), 16)
                out.append(
                    f"  [{color}]{i:<3}[/] {truncate(r['journal'], 46):<46} "
                    f"[{color}]{fmt_money(r['apc_lower_avg']):>8}[/]  {pub:<16} "
                    f"[dim]{majors}[/]"
                )
            if note:
                out.append(f"\n  [dim]{note}[/]")
            return out

        lines = [
            "[b]0.4 Most and least expensive journals[/]\n",
            "[dim]Ranked by average lower-estimate APC across all years "
            "(numeric values only).[/]",
        ]
        lines += section("Most expensive", top, "#c0392b")
        lines += section(
            "Least expensive", bottom, BAR_COLOR,
            "$0-average journals excluded (likely 'no charge' or missing data).",
        )
        return "\n".join(lines)


# ---------------------------------------------------------------- 1.1 journal table (top N)

class JournalTableView(FieldViewBase):
    """1.1: distribution of journal-level average APCs — full-width
    histogram in $250 bins. Press l to toggle log-scale bar heights
    (linear is dominated by the ~$3,000 peak)."""

    BIN_WIDTH = 250

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.can_focus = True
        self.log_scale = False

    def _histogram(self) -> pd.DataFrame:
        t = oa_pricing.journal_table()
        v = t.loc[~t.mixed_units, "apc_lower_avg"].dropna()
        v = v[v > 0]  # $0-average journals (no-charge/missing) excluded
        lo = int(v.min() // self.BIN_WIDTH) * self.BIN_WIDTH
        hi = int(v.max() // self.BIN_WIDTH + 1) * self.BIN_WIDTH
        bins = pd.cut(v, bins=range(lo, hi + self.BIN_WIDTH, self.BIN_WIDTH),
                      right=False)
        counts = bins.value_counts().sort_index()
        # rebuild a full, gap-free frame indexed by bin start
        idx = range(lo, hi, self.BIN_WIDTH)
        out = pd.DataFrame({"n": [counts.get(i, 0) for i in idx]},
                           index=pd.Index(list(idx), name="bin"))
        return out, v

    def render_text(self) -> str:
        hist, v = self._histogram()
        max_n = hist["n"].max() or 1
        scale = (lambda n: math.log10(1 + n)) if self.log_scale else (lambda n: n)
        max_s = scale(max_n) or 1

        mode = "log" if self.log_scale else "linear"
        med = v.median()
        lines = [
            "[b]1.1 Distribution of journal average APCs[/] "
            f"({len(v):,} journals, $0-average excluded)\n",
            f"[dim]Mean lower APC per journal, all years, numeric only. "
            f"${self.BIN_WIDTH} bins, {mode} heights.[/]\n",
            f"[dim]Median {fmt_money(med)} — most journals cluster near $3,000. "
            "Press l to toggle log scale.[/]\n\n",
        ]
        bar_w = 70
        for start, r in hist.iterrows():
            n = int(r["n"])
            bar_len = int(round(scale(n) / max_s * bar_w)) if n else 0
            color = GOLD_COLOR if n == max_n else BAR_COLOR
            lines.append(
                f"[{color}]█[/] {fmt_money(start):>6}  "
                f"[{color}]{'█' * bar_len}[/] {n:>6,} "
                f"({n / len(v) * 100:.1f}%)"
            )
        return "\n".join(lines)

    def on_key(self, event) -> None:
        if event.key == "l":
            event.stop()
            self.log_scale = not self.log_scale
            st = self.query_one("#field_body", Static)
            st.update(self.render_text())


# ---------------------------------------------------------------- 1. dataset browser

class DatasetBrowserView(FieldViewBase):
    """1. Dataset: browse the week's files and their data dictionaries.

    ←/↑/↓/→ move the file cursor; PageUp/PageDown are handled by the app
    (they cycle reports — from the Dataset page they're ignored there,
    see TidyTUIApp._cycle_report_dataset). Enter toggles between the file
    preview and its data dictionary.
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.can_focus = True
        self.files: list = []          # data file names (no dictionaries)
        self.cursor: int = 0
        self.show_dict: bool = False   # False: preview; True: dictionary

    def _refresh_files(self) -> None:
        self.files = [
            p.name for p in tidy.local_files(WEEK)
            if not p.name.startswith(tidy.DICTIONARY_PREFIX)
        ]
        if self.cursor >= len(self.files):
            self.cursor = max(0, len(self.files) - 1)

    def on_mount(self) -> None:
        self._refresh_files()
        self.focus()
        self._update()

    def _update(self) -> None:
        st = self.query_one("#field_body", Static)
        st.update(self.render_text())

    def render_text(self) -> str:
        self._refresh_files()
        week_info = tidy.describe_week(WEEK)
        lines = [
            "[b]1. Dataset — open-access APC files[/]\n",
            f"[dim]{week_info} · folder: {tidy.week_dir(WEEK)}[/]\n\n",
        ]
        if not self.files:
            lines.append("[dim]No data files found for this week.[/]")
            return "\n".join(lines)

        # file list with cursor
        for i, name in enumerate(self.files):
            marker = "▸ " if i == self.cursor else "  "
            style = "[b]" if i == self.cursor else "[dim]"
            has_dict = tidy.dictionary_path(WEEK, name) is not None
            dict_note = "  [dim](dictionary attached)[/]" if has_dict else ""
            lines.append(f"{style}{marker}{name}{dict_note}[/]")
        lines.append("")

        if self.show_dict:
            lines.append(self._render_dictionary())
        else:
            lines.append(self._render_preview())
        lines.append(
            "\n[dim]↑/↓ move cursor · Enter: preview / data dictionary[/]"
        )
        return "\n".join(lines)

    def _current_file(self) -> str:
        return self.files[self.cursor] if self.files else ""

    def _render_preview(self) -> str:
        name = self._current_file()
        if not name:
            return ""
        try:
            df = tidy.load_frame(WEEK, name)
        except Exception as exc:
            return f"[dim]Could not load {name}: {exc}[/]"
        summary = tidy.df_summary(df)
        lines = [
            f"[b]{name}[/] — {summary['rows']:,} rows × {summary['columns']} columns "
            f"({summary['memory_mb']} MB in memory)",
            "",
        ]
        # column overview: name, dtype, non-null, sample values
        col_w = max(len(str(c)) for c in df.columns)
        col_w = min(col_w, 28)
        lines.append(f"  {'column':<{col_w}}  {'type':<10} {'non-null':>9}  sample")
        lines.append(f"  {'-' * col_w}  {'-' * 10} {'-' * 9}  {'-' * 30}")
        for c in df.columns:
            s = df[c]
            nn = int(s.notna().sum())
            dtype = str(s.dtype)
            sample_vals = s.dropna().unique()[:2]
            sample = ", ".join(str(v)[:15] for v in sample_vals)
            lines.append(
                f"  [{GOLD_COLOR}]{str(c):<{col_w}}[/]  {dtype:<10} {nn:>9,}  "
                f"[dim]{truncate(sample, 30)}[/]"
            )
        lines.append("")
        lines.append(f"  [dim]First 3 rows:[/]")
        preview = df.head(3)
        for _, r in preview.iterrows():
            vals = ", ".join(str(v)[:18] for v in r.tolist()[:6])
            lines.append(f"    [dim]{vals}[/]")
        return "\n".join(lines)

    def _render_dictionary(self) -> str:
        name = self._current_file()
        if not name:
            return ""
        dic = tidy.load_dictionary(WEEK, name)
        if dic is None:
            return (
                f"[dim]No data dictionary attached to {name}. "
                "Convention: _data_dictionary_<stem>.csv in the week folder.[/]"
            )
        cols = {str(c).strip().lower(): c for c in dic.columns}
        var_col = cols.get("variable")
        desc_col = cols.get("description")
        cls_col = cols.get("class") or cols.get("type")
        lines = [f"[b]Data dictionary — {name}[/]\n"]
        if var_col is None or desc_col is None:
            lines.append("[dim]Dictionary is missing 'variable'/'description' columns.[/]")
            return "\n".join(lines)
        var_w = min(max(len(str(dic.iloc[i][var_col])) for i in range(len(dic))), 26)
        cls_w = 10
        desc_w = 44  # description wraps across lines within this width
        lines.append(
            f"  [{'#aaaaaa'}]{'variable':<{var_w}}  {'class':<{cls_w}}  "
            f"{'description':<{desc_w}}[/]"
        )
        lines.append(f"  {'-' * var_w}  {'-' * cls_w}  {'-' * desc_w}")
        for i in range(len(dic)):
            v = truncate(str(dic.iloc[i][var_col]), var_w)
            cls = truncate(str(dic.iloc[i][cls_col]), cls_w) if cls_col else ""
            desc = str(dic.iloc[i][desc_col])
            # wrap description onto multiple lines within desc_w
            desc_lines = _wrap_text(desc, desc_w) or [""]
            first = True
            for dl in desc_lines:
                if first:
                    lines.append(
                        f"  [{GOLD_COLOR}]{v:<{var_w}}[/]  {cls:<{cls_w}}  "
                        f"[dim]{dl:<{desc_w}}[/]"
                    )
                    first = False
                else:
                    # continuation lines align under the description column
                    lines.append(
                        f"  {' ' * (var_w + 2 + cls_w + 2)}[dim]{dl:<{desc_w}}[/]"
                    )
        return "\n".join(lines)

    def on_key(self, event) -> None:
        if event.key in ("up", "left"):
            event.stop()
            if self.files:
                self.cursor = (self.cursor - 1) % len(self.files)
                self._update()
        elif event.key in ("down", "right"):
            event.stop()
            if self.files:
                self.cursor = (self.cursor + 1) % len(self.files)
                self._update()
        elif event.key == "enter":
            event.stop()
            self.show_dict = not self.show_dict
            self._update()


# ---------------------------------------------------------------- main app

# Reports for the current dataset (open-access APC, 2026-12-29).
REPORT_ITEMS = [
    ("pub", "0.1  Publisher revenue drilldown (gold vs hybrid)"),
    ("trend", "0.2  APC trend 2015-2018"),
    ("discipline", "0.3  Discipline distribution (who pays the most)"),
    ("extremes", "0.4  Most & least expensive journals"),
    ("wizard", "1.0  Wizard: publication count & avg cost for my OECD major"),
    ("jtable", "1.1  Journal APC distribution (histogram)"),
    ("field", "2.1  Field-level APC averages + assumptions"),
    ("pie", "2.2  Journal distribution by OECD major"),
    ("byear", "2.3  APC averages by major and year"),
    ("geo", "2.4  Author geography by OECD major"),
]

# Top-level menu: Dataset browser first, then Reports.
ROOT_MENU_ITEMS = [
    ("dataset", "1. Dataset — browse files & data dictionaries"),
    ("reports", "2. Reports — open-access APC explorations"),
]

VIEW_CLASSES = {
    "trend": TrendView,
    "discipline": DisciplineView,
    "jtable": JournalTableView,
    "field": FieldAveragesView,
    "pie": DistributionView,
    "byear": ByYearView,
    "geo": GeographyView,
    "extremes": ExtremesTableView,
}


class TidyTUIApp(App):
    """TidyTuesday Lab — terminal explorer."""

    TITLE = "TidyTuesday Lab"
    SUB_TITLE = f"Open-Access Pricing ({WEEK})"

    CSS = """
    Screen { layout: vertical; }
    #intro { padding: 0 2; height: auto; }
    #menu_list { height: 6; margin: 0 2; border: round $primary; }
    #reports_list { height: 12; margin: 0 2; border: round $primary; }
    #back_bar { padding: 0 2; height: auto; }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("escape", "back", "Back", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(
            "[b]TidyTuesday Lab — terminal explorer[/]\n"
            "Pick a section to begin.\n",
            id="intro",
        )
        yield self._build_menu()
        yield Static(
            "[dim]↑/↓ select · Enter open · m menu · q quit[/]",
            id="back_bar",
        )
        yield Footer()

    def _build_menu(self) -> OptionList:
        menu = OptionList(id="menu_list")
        menu.add_options([Option(label, id=key) for key, label in ROOT_MENU_ITEMS])
        return menu

    def _build_reports_menu(self) -> OptionList:
        menu = OptionList(id="reports_list")
        menu.add_options([Option(label, id=key) for key, label in REPORT_ITEMS])
        return menu

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        key = event.option_id
        if key == "dataset":
            self._show_dataset()
        elif key == "reports":
            self._show_reports()
        elif key == "pub":
            self._show_publisher_flow()
        elif key == "wizard":
            self._show_wizard()
        elif key in VIEW_CLASSES:
            self._show_simple_view(VIEW_CLASSES[key])

    def _show_dataset(self) -> None:
        self._hide_menus()
        self._remove_report_views()
        self.query_one("#intro").update("")
        self.mount(DatasetBrowserView(), before=self.query_one("#back_bar"))
        self.query_one("#back_bar").update(
            "[dim]↑/↓ move cursor · Enter preview/dictionary · m menu · q quit[/]"
        )

    def _show_reports(self) -> None:
        self._hide_menus()
        self._remove_report_views()
        self.query_one("#intro").update(
            f"[b]2. Reports — Open-Access Pricing ({WEEK})[/]\n"
            "Pick a report. PageUp/PageDown jump between reports from anywhere.\n"
        )
        # reuse the existing reports list if present (remove() is deferred
        # in Textual 8, so remounting would collide on the duplicate id)
        rm = self._reports_menu()
        if rm is None:
            rm = self._build_reports_menu()
            self.mount(rm, before=self.query_one("#back_bar"))
        rm.display = True
        self.query_one("#back_bar").update(
            "[dim]↑/↓ select · Enter open · PageUp/Down cycle reports · m menu · q quit[/]"
        )
        rm.focus()

    def _hide_menus(self) -> None:
        """Hide both menus instead of removing them: Textual 8 defers
        remove(), and they are reused when returning (action_back)."""
        for menu in self.query("#menu_list"):
            menu.display = False
        for menu in self.query("#reports_list"):
            menu.display = False

    def _root_menu(self) -> OptionList | None:
        menus = [w for w in self.screen.children
                 if isinstance(w, OptionList) and getattr(w, "id", None) == "menu_list"]
        return menus[0] if menus else None

    def _reports_menu(self) -> OptionList | None:
        menus = [w for w in self.screen.children
                 if isinstance(w, OptionList) and getattr(w, "id", None) == "reports_list"]
        return menus[0] if menus else None

    def _show_root_menu(self) -> OptionList:
        menu = self._root_menu()
        if menu is None:
            menu = self._build_menu()
            self.mount(menu, before=self.query_one("#back_bar"))
        menu.display = True
        return menu

    def _show_publisher_flow(self) -> None:
        self._hide_menus()
        self.query_one("#intro").update(
            "[b]0.1 Which publishers make the most from APCs — gold or hybrid?[/]\n"
            "Select a publisher to drill into its revenue. Estimates are lower-bound "
            "(non-numeric pricing counts as $0).\n"
        )
        self._remove_report_views()
        self.mount(
            PublisherList(id="publisher_list", on_select=self._open_publisher),
            before=self.query_one("#back_bar"),
        )
        self.query_one("#back_bar").update("[dim]↑/↓ select · Enter drill in · m menu · q quit[/]")
        self.query_one("#publisher_list").focus()

    def _open_publisher(self, pub: str) -> None:
        self.query_one("#publisher_list").remove()
        self.query_one("#back_bar").update(
            f"[b]{pub}[/] drilldown · Esc back · ↑/↓ cycle publishers · m menu · q quit"
        )
        self.mount(DrilldownView(pub, on_cycle=self._cycle_publisher))

    def _cycle_publisher(self, delta: int) -> None:
        """↑/↓ inside a drilldown: move to the next/previous publisher
        (wrap-around). The drilldown view is reused in place (its panels
        are rebuilt), since Textual 8 defers remove() and remounting a
        second DrilldownView would collide on internal Static ids."""
        if not getattr(self, "_pub_order", None):
            self._pub_order = [r["parent_publisher"] for _, r in
                               oa_pricing.publisher_revenue().iterrows()]
        pubs = self._pub_order
        dd = list(self.query(DrilldownView))
        if not dd:
            return
        view = dd[0]
        try:
            idx = pubs.index(view.publisher)
        except ValueError:
            idx = 0
        nxt = pubs[(idx + delta) % len(pubs)]
        view.publisher = nxt  # reactive -> triggers refresh
        view.refresh_panels()
        self.query_one("#back_bar").update(
            f"[b]{nxt}[/] drilldown · Esc back · ↑/↓ cycle publishers · m menu · q quit"
        )
        view.focus()

    def _show_wizard(self) -> None:
        self._hide_menus()
        self._remove_report_views()
        self.query_one("#intro").update("")
        self.mount(MajorWizard(), before=self.query_one("#back_bar"))
        self.query_one("#back_bar").update(
            "[dim]wizard: ↑/↓ select · Enter next step · Esc previous step / menu · m menu · q quit[/]"
        )

    def _show_simple_view(self, view_cls) -> None:
        self._hide_menus()
        self._remove_report_views()
        self.query_one("#intro").update("")
        self.mount(view_cls(), before=self.query_one("#back_bar"))
        self.query_one("#back_bar").update(
            "[dim]PageUp/PageDown cycle reports · m menu · q quit[/]"
        )

    def _remove_report_views(self) -> None:
        """Remove any currently mounted report/flow views (Textual 8
        defers remove(), so this only takes effect after a pause — fine
        for navigation between distinct view types)."""
        for cls in (DrilldownView, PublisherList, MajorWizard, TrendView,
                    DisciplineView, JournalTableView, FieldAveragesView,
                    DistributionView, ByYearView, GeographyView,
                    ExtremesTableView, DatasetBrowserView):
            for w in list(self.query(cls)):
                w.remove()

    def _on_dataset_page(self) -> bool:
        v = list(self.query(DatasetBrowserView))
        return bool(v) and v[0].display

    def _cycle_report(self, delta: int) -> None:
        """PageUp/PageDown: jump directly to the next/previous report in
        menu order. From the Dataset page, the keys do nothing (↑/↓ and
        ←/→ move the file cursor there instead)."""
        if self._on_dataset_page():
            return
        # current position: which report key is open, or None if not in a report
        current = None
        if self.query(PublisherList):
            current = "pub"
        elif self.query(MajorWizard):
            current = "wizard"
        else:
            for key, cls in VIEW_CLASSES.items():
                if self.query(cls):
                    current = key
                    break
        keys = [k for k, _ in REPORT_ITEMS]
        if current is None:
            # not inside a report: open the reports list (or first report)
            if self._reports_menu() and self._reports_menu().display:
                return
            self._show_reports()
            return
        idx = keys.index(current) if current in keys else 0
        idx = (idx + delta) % len(keys)
        key = keys[idx]
        if key == "pub":
            self._show_publisher_flow()
        elif key == "wizard":
            self._show_wizard()
        else:
            self._show_simple_view(VIEW_CLASSES[key])

    def action_back(self) -> None:
        # back to the main menu from anywhere
        self._remove_report_views()
        self.query_one("#intro").update(
            "[b]TidyTuesday Lab — terminal explorer[/]\nPick a section to begin.\n"
        )
        menu = self._show_root_menu()
        self.query_one("#back_bar").update(
            "[dim]↑/↓ select · Enter open · m menu · q quit[/]"
        )
        menu.focus()

    BINDINGS = [
        # "m" anywhere -> main menu; PageUp/Down cycle reports; priority so
        # they win over child widgets (OptionList, TabbedContent, ...)
        Binding("m", "to_menu", "Main menu", show=False, priority=True),
        Binding("pageup", "report_prev", "Prev report", show=False, priority=True),
        Binding("pagedown", "report_next", "Next report", show=False, priority=True),
    ]

    def action_report_prev(self) -> None:
        self._cycle_report(-1)

    def action_report_next(self) -> None:
        self._cycle_report(1)

    def action_to_menu(self) -> None:
        # no-op if we're already at the menu
        menus = [w for w in self.screen.children
                 if isinstance(w, OptionList) and getattr(w, "id", None) == "menu_list"]
        if menus and menus[0].display:
            menus[0].focus()
            return
        self.action_back()

    def on_key(self, event) -> None:
        # catch these from anywhere, even when focus is inside a widget
        # that doesn't pass unknown keys through
        if event.key == "m":
            event.stop()
            self.action_to_menu()
        elif event.key in ("pageup", "pagedown"):
            event.stop()
            self._cycle_report(-1 if event.key == "pageup" else 1)


if __name__ == "__main__":
    if not ensure_dataset():
        sys.exit(1)
    TidyTUIApp().run()