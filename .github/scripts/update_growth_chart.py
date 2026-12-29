#!/usr/bin/env python3
"""Generate light/dark growth SVG charts from OneTeraBitClub git history."""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import re
import subprocess
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape


COUNT_RE = re.compile(r'(The "1 TeraBit Club" currently consists of )(\d+)( members\.)')
TABLE_RE = re.compile(
    r"<!-- GROWTH_TABLE_START -->.*?<!-- GROWTH_TABLE_END -->",
    re.DOTALL,
)
CONTINENT_TABLE_RE = re.compile(
    r"<!-- CONTINENT_TABLE_START -->.*?<!-- CONTINENT_TABLE_END -->",
    re.DOTALL,
)
MEMBERS_TABLE_RE = re.compile(
    r"<!-- MEMBERS_TABLE_START -->.*?<!-- MEMBERS_TABLE_END -->",
    re.DOTALL,
)
OPERATOR_TABLE_RE = re.compile(
    r"<!-- OPERATOR_TABLE_START -->.*?<!-- OPERATOR_TABLE_END -->",
    re.DOTALL,
)

OPERATOR_PREFIXES: list[tuple[str, str]] = [
    ("equinix ", "Equinix"),
    ("de-cix ", "DE-CIX"),
    ("ix.br ", "NIC.br (IX.br)"),
    ("linx ", "LINX"),
    ("bbix ", "BBIX (SoftBank)"),
    ("epix.", "EPIX (e-Południe)"),
    ("epix ", "EPIX (e-Południe)"),
    ("jpnap ", "INTERNET MULTIFEED (JPNAP)"),
    ("ams-ix ", "AMS-IX"),
    ("france-ix ", "France-IX"),
    ("megaport ", "Megaport"),
    ("netnod ", "Netnod"),
    ("nyiix ", "Telehouse (NYIIX)"),
    ("edgeix ", "EdgeIX"),
    ("jpix ", "JPIX"),
    ("cix-", "Community IX"),
]

OPERATOR_DOMAINS: list[tuple[str, str]] = [
    ("equinix.com", "Equinix"),
    ("de-cix.net", "DE-CIX"),
    ("de-cix.in", "DE-CIX"),
    ("ix.br", "NIC.br (IX.br)"),
    ("linx.net", "LINX"),
    ("bbix.net", "BBIX (SoftBank)"),
    ("communityix.org", "Community IX"),
    ("epix.net.pl", "EPIX (e-Południe)"),
    ("jpnap.net", "INTERNET MULTIFEED (JPNAP)"),
    ("ams-ix.net", "AMS-IX"),
    ("franceix.net", "France-IX"),
    ("megaport.com", "Megaport"),
    ("netnod.se", "Netnod"),
    ("nyiix.net", "Telehouse (NYIIX)"),
    ("edgeix.net", "EdgeIX"),
    ("jpix.ad.jp", "JPIX"),
]

# Common city -> (Country, Continent) for multi-location IXP names (e.g. "DE-CIX <City>", "Equinix <City>")
CITY_GEO: dict[str, tuple[str, str]] = {
    "amsterdam": ("Netherlands", "Europe"),
    "ashburn": ("United States", "North America"),
    "atlanta": ("United States", "North America"),
    "barcelona": ("Spain", "Europe"),
    "berlin": ("Germany", "Europe"),
    "bogota": ("Colombia", "South America"),
    "boston": ("United States", "North America"),
    "brasilia": ("Brazil", "South America"),
    "brasília": ("Brazil", "South America"),
    "brussels": ("Belgium", "Europe"),
    "bucharest": ("Romania", "Europe"),
    "budapest": ("Hungary", "Europe"),
    "buenos aires": ("Argentina", "South America"),
    "chicago": ("United States", "North America"),
    "copenhagen": ("Denmark", "Europe"),
    "dallas": ("United States", "North America"),
    "denver": ("United States", "North America"),
    "dubai": ("United Arab Emirates", "Asia"),
    "dublin": ("Ireland", "Europe"),
    "dusseldorf": ("Germany", "Europe"),
    "düsseldorf": ("Germany", "Europe"),
    "fortaleza": ("Brazil", "South America"),
    "fortalzea": ("Brazil", "South America"),
    "frankfurt": ("Germany", "Europe"),
    "geneva": ("Switzerland", "Europe"),
    "hamburg": ("Germany", "Europe"),
    "helsinki": ("Finland", "Europe"),
    "hong kong": ("Hong Kong", "Asia"),
    "houston": ("United States", "North America"),
    "istanbul": ("Turkey", "Europe"),
    "jakarta": ("Indonesia", "Asia"),
    "johannesburg": ("South Africa", "Africa"),
    "kuala lumpur": ("Malaysia", "Asia"),
    "lagos": ("Nigeria", "Africa"),
    "lisbon": ("Portugal", "Europe"),
    "london": ("United Kingdom", "Europe"),
    "los angeles": ("United States", "North America"),
    "madrid": ("Spain", "Europe"),
    "manchester": ("United Kingdom", "Europe"),
    "manila": ("Philippines", "Asia"),
    "marseille": ("France", "Europe"),
    "melbourne": ("Australia", "Oceania"),
    "mexico city": ("Mexico", "North America"),
    "miami": ("United States", "North America"),
    "milan": ("Italy", "Europe"),
    "montreal": ("Canada", "North America"),
    "moscow": ("Russia", "Europe"),
    "mumbai": ("India", "Asia"),
    "munich": ("Germany", "Europe"),
    "new york": ("United States", "North America"),
    "osaka": ("Japan", "Asia"),
    "oslo": ("Norway", "Europe"),
    "palermo": ("Italy", "Europe"),
    "paris": ("France", "Europe"),
    "perth": ("Australia", "Oceania"),
    "phoenix": ("United States", "North America"),
    "porto alegre": ("Brazil", "South America"),
    "prague": ("Czechia", "Europe"),
    "rio de janeiro": ("Brazil", "South America"),
    "riyadh": ("Saudi Arabia", "Asia"),
    "rome": ("Italy", "Europe"),
    "san jose": ("United States", "North America"),
    "santiago": ("Chile", "South America"),
    "sao paulo": ("Brazil", "South America"),
    "são paulo": ("Brazil", "South America"),
    "seattle": ("United States", "North America"),
    "seoul": ("South Korea", "Asia"),
    "silicon valley": ("United States", "North America"),
    "singapore": ("Singapore", "Asia"),
    "sofia": ("Bulgaria", "Europe"),
    "stockholm": ("Sweden", "Europe"),
    "sydney": ("Australia", "Oceania"),
    "taipei": ("Taiwan", "Asia"),
    "tokyo": ("Japan", "Asia"),
    "toronto": ("Canada", "North America"),
    "vienna": ("Austria", "Europe"),
    "warsaw": ("Poland", "Europe"),
    "washington": ("United States", "North America"),
    "washington dc": ("United States", "North America"),
    "zurich": ("Switzerland", "Europe"),
    "zürich": ("Switzerland", "Europe"),
}

# ISO 3166-1 alpha-2 -> (Country, Continent)
ISO2_GEO: dict[str, tuple[str, str]] = {
    "AE": ("United Arab Emirates", "Asia"),
    "AR": ("Argentina", "South America"),
    "AT": ("Austria", "Europe"),
    "AU": ("Australia", "Oceania"),
    "BE": ("Belgium", "Europe"),
    "BG": ("Bulgaria", "Europe"),
    "BR": ("Brazil", "South America"),
    "CA": ("Canada", "North America"),
    "CH": ("Switzerland", "Europe"),
    "CL": ("Chile", "South America"),
    "CN": ("China", "Asia"),
    "CO": ("Colombia", "South America"),
    "CZ": ("Czechia", "Europe"),
    "DE": ("Germany", "Europe"),
    "DK": ("Denmark", "Europe"),
    "EG": ("Egypt", "Africa"),
    "ES": ("Spain", "Europe"),
    "FI": ("Finland", "Europe"),
    "FR": ("France", "Europe"),
    "GB": ("United Kingdom", "Europe"),
    "GR": ("Greece", "Europe"),
    "HK": ("Hong Kong", "Asia"),
    "HU": ("Hungary", "Europe"),
    "ID": ("Indonesia", "Asia"),
    "IE": ("Ireland", "Europe"),
    "IL": ("Israel", "Asia"),
    "IN": ("India", "Asia"),
    "IT": ("Italy", "Europe"),
    "JP": ("Japan", "Asia"),
    "KE": ("Kenya", "Africa"),
    "KR": ("South Korea", "Asia"),
    "LU": ("Luxembourg", "Europe"),
    "MX": ("Mexico", "North America"),
    "MY": ("Malaysia", "Asia"),
    "NG": ("Nigeria", "Africa"),
    "NL": ("Netherlands", "Europe"),
    "NO": ("Norway", "Europe"),
    "NZ": ("New Zealand", "Oceania"),
    "PE": ("Peru", "South America"),
    "PH": ("Philippines", "Asia"),
    "PL": ("Poland", "Europe"),
    "PT": ("Portugal", "Europe"),
    "RO": ("Romania", "Europe"),
    "RS": ("Serbia", "Europe"),
    "RU": ("Russia", "Europe"),
    "SA": ("Saudi Arabia", "Asia"),
    "SE": ("Sweden", "Europe"),
    "SG": ("Singapore", "Asia"),
    "SK": ("Slovakia", "Europe"),
    "TH": ("Thailand", "Asia"),
    "TR": ("Turkey", "Europe"),
    "TW": ("Taiwan", "Asia"),
    "UA": ("Ukraine", "Europe"),
    "UK": ("United Kingdom", "Europe"),
    "US": ("United States", "North America"),
    "VN": ("Vietnam", "Asia"),
    "ZA": ("South Africa", "Africa"),
}


def git_commits(repo: Path) -> list[tuple[str, str, str]]:
    """Return chronological first-parent commits as (sha, iso_date, subject)."""
    out = subprocess.check_output(
        ["git", "-C", str(repo), "log", "--first-parent", "--reverse", "--format=%H|%aI|%s"],
        text=True,
    )
    commits = []
    for line in out.strip().splitlines():
        if not line:
            continue
        sha, iso_date, subject = line.split("|", 2)
        commits.append((sha, iso_date, subject))
    return commits


def parse_member_cell(cell: str) -> tuple[str, str]:
    """Extract (name, url) from a Markdown table Member cell."""
    text = cell.strip()
    m = re.fullmatch(r"\[(.+?)\]\(([^)]+)\)", text)
    if m:
        name = m.group(1).replace("\\|", "|").strip()
        url = m.group(2).strip()
        return name, url
    return text.replace("\\|", "|").strip(), ""


def parse_table_members(readme_text: str) -> list[tuple[str, str, str, str]]:
    """Extract (name, url, country, continent) rows from MEMBERS_TABLE in README.md."""
    m = MEMBERS_TABLE_RE.search(readme_text)
    if not m:
        return []
    rows: list[tuple[str, str, str, str]] = []
    has_index_col: bool | None = None
    for raw in m.group(0).splitlines():
        s = raw.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", s.strip("|"))]
        if not cells:
            continue
        if cells[0] == "#":
            has_index_col = True
            continue
        if cells[0] == "Member":
            has_index_col = False
            continue
        if all(c and set(c) <= set("-: ") for c in cells):
            continue

        use_index = has_index_col if has_index_col is not None else (
            len(cells) >= 4 and (cells[0] == "" or cells[0].isdigit())
        )
        offset = 1 if use_index else 0
        if len(cells) <= offset:
            continue
        name, url = parse_member_cell(cells[offset])
        if not name or name == "Member":
            continue
        country = cells[offset + 1] if len(cells) > offset + 1 else ""
        continent = cells[offset + 2] if len(cells) > offset + 2 else ""
        if not url and len(cells) > offset + 3 and cells[offset + 3].startswith("http"):
            url = cells[offset + 3]
        rows.append((name, url, country, continent))
    return rows


def parse_members(readme_text: str) -> list[tuple[str, str]]:
    """Extract (name, url) tuples from README.md (supporting bullet list and/or members table)."""
    bullet_entries: list[tuple[str, str]] = []
    for raw in readme_text.splitlines():
        line = raw.strip()
        if not line.startswith("* "):
            continue
        body = line[2:].strip()
        if ":" in body:
            name, url = body.split(":", 1)
            bullet_entries.append((name.strip(), url.strip()))
        else:
            bullet_entries.append((body, ""))

    table_rows = parse_table_members(readme_text)
    if not table_rows:
        return bullet_entries

    bullet_urls = {n.lower(): u for n, u in bullet_entries if u}
    merged: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, url, _, _ in table_rows:
        resolved_url = url or bullet_urls.get(name.lower(), "")
        merged.append((name, resolved_url))
        seen.add(name.lower())
    for name, url in bullet_entries:
        if name.lower() not in seen:
            merged.append((name, url))
            seen.add(name.lower())
    return merged


def normalize_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def diff_commit_member_details(
    prev: list[tuple[str, str]],
    curr: list[tuple[str, str]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Return unpaired (added_entries, removed_entries) after pairing renames and URL updates."""
    prev_set = set(prev)
    curr_set = set(curr)
    added = [e for e in curr if e not in prev_set]
    removed = [e for e in prev if e not in curr_set]

    if not added or not removed:
        return added, removed

    # 1. Pair entries with identical case-insensitive names (URL/casing updates).
    rem_used = [False] * len(removed)
    add_used = [False] * len(added)
    for i, (r_name, _) in enumerate(removed):
        for j, (a_name, _) in enumerate(added):
            if not add_used[j] and r_name.lower() == a_name.lower():
                rem_used[i] = True
                add_used[j] = True
                break

    # 2. Pair entries with identical URLs (name renames/expansions).
    for i, (_, r_url) in enumerate(removed):
        if rem_used[i] or not r_url:
            continue
        rn = normalize_url(r_url)
        for j, (_, a_url) in enumerate(added):
            if not add_used[j] and a_url and rn == normalize_url(a_url):
                rem_used[i] = True
                add_used[j] = True
                break

    # 3. Pair remaining 1-to-1 replacements within the same commit by highest similarity.
    rem_left = [removed[i] for i, used in enumerate(rem_used) if not used]
    add_left = [added[j] for j, used in enumerate(add_used) if not used]
    while rem_left and add_left:
        _, bi, bj = max(
            (
                (
                    difflib.SequenceMatcher(
                        None, f"{r[0]} {r[1]}".lower(), f"{a[0]} {a[1]}".lower()
                    ).ratio(),
                    i,
                    j,
                )
                for i, r in enumerate(rem_left)
                for j, a in enumerate(add_left)
            ),
            key=lambda item: item[0],
        )
        rem_left.pop(bi)
        add_left.pop(bj)

    return add_left, rem_left


def compute_monthly_series(
    repo: Path,
) -> tuple[list[dict], int, dict[int, list[tuple[str, str]]]]:
    """Compute monthly growth records and per-year added member lists from git history."""
    commits = git_commits(repo)
    monthly: dict[str, dict[str, int]] = defaultdict(lambda: {"added": 0, "rem": 0})
    added_by_year: dict[int, list[tuple[str, str]]] = defaultdict(list)
    prev_entries: list[tuple[str, str]] = []
    first_ym: str | None = None
    last_ym: str | None = None

    for sha, iso_date, _subject in commits:
        ym = iso_date[:7]
        yr = int(iso_date[:4])
        if first_ym is None:
            first_ym = ym
        last_ym = ym

        try:
            readme = subprocess.check_output(
                ["git", "-C", str(repo), "show", f"{sha}:README.md"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
        except subprocess.CalledProcessError:
            continue

        curr_entries = parse_members(readme)
        added_entries, removed_entries = diff_commit_member_details(prev_entries, curr_entries)
        if added_entries or removed_entries:
            monthly[ym]["added"] += len(added_entries)
            monthly[ym]["rem"] += len(removed_entries)
            added_by_year[yr].extend(added_entries)

        prev_entries = curr_entries

    if first_ym is None or last_ym is None:
        raise RuntimeError("No commits with README.md found in repository.")

    now_ym = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    end_ym = max(last_ym, now_ym)

    sy, sm = map(int, first_ym.split("-"))
    ey, em = map(int, end_ym.split("-"))

    records: list[dict] = []
    cum_total = 0
    y, m = sy, sm
    while (y, m) <= (ey, em):
        ym = f"{y:04d}-{m:02d}"
        ev = monthly[ym]
        added = ev["added"]
        cum_total += added - ev["rem"]
        records.append(
            {
                "ym": ym,
                "year": y,
                "month": m,
                "added": added,
                "rem": ev["rem"],
                "cum": cum_total,
            }
        )
        m += 1
        if m > 12:
            m = 1
            y += 1

    return records, len(prev_entries), added_by_year


THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#656d76",
        "grid": "#d8dee4",
        "line": "#0969da",
        "added": "#1a7f37",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "grid": "#30363d",
        "line": "#58a6ff",
        "added": "#3fb950",
    },
}


def render_svg(records: list[dict], theme_name: str) -> str:
    t = THEMES[theme_name]
    W, H = 820, 320
    pad_l, pad_r, pad_t, pad_b = 50, 50, 62, 46
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    total_members = records[-1]["cum"]
    total_added = sum(r["added"] for r in records)
    total_rem = sum(r["rem"] for r in records)
    max_cum = max(90, ((total_members + 14) // 15) * 15)
    max_bar = max(35, max(r["added"] for r in records) + 2)

    n = len(records)
    step_x = plot_w / n

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="OneTeraBitClub Monthly Member Growth">',
        '<style>',
        '  text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }',
        '</style>',
        f'<rect x="0.5" y="0.5" width="{W-1}" height="{H-1}" rx="8" fill="{t["bg"]}" stroke="{t["border"]}"/>',
        # Header title & summary
        f'<text x="20" y="28" font-size="15" font-weight="600" fill="{t["text"]}">OneTeraBitClub Monthly Growth</text>',
        f'<text x="{W-20}" y="28" text-anchor="end" font-size="12" fill="{t["muted"]}">{total_members} members · +{total_added} added · -{total_rem} removed</text>',
    ]

    # Grid lines + Left Y axis (Cumulative) + Right Y axis (Monthly additions)
    cum_steps = 4
    for i in range(cum_steps + 1):
        val = round(max_cum * i / cum_steps)
        y = pad_t + plot_h - (val / max_cum) * plot_h
        dash = "" if i == 0 else ' stroke-dasharray="3,3"'
        parts.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{W - pad_r}" y2="{y:.1f}" stroke="{t["grid"]}" stroke-width="1"{dash}/>'
        )
        parts.append(
            f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="12" fill="{t["muted"]}">{val}</text>'
        )

    bar_ticks = [10, 20, 30]
    for b in bar_ticks:
        if b <= max_bar:
            y = pad_t + plot_h - (b / max_bar) * plot_h
            parts.append(
                f'<text x="{W - pad_r + 8}" y="{y + 4:.1f}" text-anchor="start" font-size="12" fill="{t["muted"]}">+{b}</text>'
            )

    # Year markers on X axis
    for i, r in enumerate(records):
        if r["month"] == 1:
            x = pad_l + i * step_x
            parts.append(
                f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t + plot_h}" stroke="{t["grid"]}" stroke-opacity="0.55" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{x + 3:.1f}" y="{pad_t + plot_h + 16}" text-anchor="start" font-size="12" fill="{t["muted"]}">{r["year"]}</text>'
            )

    # Monthly bars (Added)
    base_y = pad_t + plot_h
    bw = max(4.0, step_x - 3.0)
    for i, r in enumerate(records):
        bx = pad_l + i * step_x + (step_x - bw) / 2
        if r["added"] > 0:
            h_bar = (r["added"] / max_bar) * plot_h
            parts.append(
                f'<rect x="{bx:.1f}" y="{base_y - h_bar:.1f}" width="{bw:.1f}" height="{h_bar:.1f}" rx="1.5" fill="{t["added"]}" fill-opacity="0.9"/>'
            )
        if r["added"] >= 4:
            top_y = base_y - (r["added"] / max_bar) * plot_h - 4
            parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{top_y:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="{t["text"]}">+{r["added"]}</text>'
            )

    # Cumulative line
    pts = []
    for i, r in enumerate(records):
        cx = pad_l + i * step_x + step_x / 2
        cy = pad_t + plot_h - (r["cum"] / max_cum) * plot_h
        pts.append((cx, cy, r))

    path_d = " ".join(
        f'{"M" if i == 0 else "L"}{cx:.1f},{cy:.1f}' for i, (cx, cy, _) in enumerate(pts)
    )
    parts.append(
        f'<path d="{path_d}" fill="none" stroke="{t["line"]}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>'
    )

    for i, (cx, cy, r) in enumerate(pts):
        if r["added"] > 0 or r["rem"] > 0 or i == len(pts) - 1:
            rad = 4.0 if i == len(pts) - 1 else 2.8
            parts.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rad}" fill="{t["line"]}" stroke="{t["bg"]}" stroke-width="1.2"/>'
            )

    # Final cumulative value label
    last_cx, last_cy, last_r = pts[-1]
    parts.append(
        f'<text x="{last_cx - 4:.1f}" y="{last_cy - 8:.1f}" text-anchor="end" font-size="12" font-weight="700" fill="{t["line"]}">{escape(str(last_r["cum"]))}</text>'
    )

    # Bottom legend
    ly = H - 12
    parts.extend(
        [
            f'<line x1="20" y1="{ly - 4}" x2="34" y2="{ly - 4}" stroke="{t["line"]}" stroke-width="2.5"/>',
            f'<text x="40" y="{ly}" font-size="12" fill="{t["muted"]}">Cumulative total (left axis)</text>',
            f'<rect x="235" y="{ly - 9}" width="10" height="10" rx="2" fill="{t["added"]}"/>',
            f'<text x="250" y="{ly}" font-size="12" fill="{t["muted"]}">Added (right axis)</text>',
        ]
    )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_yearly_table(records: list[dict]) -> str:
    """Render a Markdown table summarizing member growth per year."""
    by_year: dict[int, dict[str, int]] = {}
    for r in records:
        yr = r["year"]
        if yr not in by_year:
            by_year[yr] = {"added": 0, "rem": 0, "end": 0}
        by_year[yr]["added"] += r["added"]
        by_year[yr]["rem"] += r["rem"]
        by_year[yr]["end"] = r["cum"]

    lines = [
        "<!-- GROWTH_TABLE_START -->",
        "",
        "| Year | Added | Removed | Net Change | Year-End Total |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    total_added = 0
    total_rem = 0
    for yr in sorted(by_year):
        s = by_year[yr]
        net = s["added"] - s["rem"]
        total_added += s["added"]
        total_rem += s["rem"]
        rem_str = f"-{s['rem']}" if s["rem"] else "0"
        net_str = f"+{net}" if net > 0 else str(net)
        lines.append(
            f"| {yr} | {s['added']} | {rem_str} | {net_str} | {s['end']} |"
        )

    total_net = total_added - total_rem
    total_rem_str = f"-{total_rem}" if total_rem else "0"
    total_net_str = f"+{total_net}" if total_net > 0 else str(total_net)
    final_total = records[-1]["cum"]
    lines.append(
        f"| **Total** | **{total_added}** | **{total_rem_str}** | **{total_net_str}** | **{final_total}** |"
    )
    lines.extend(["", "<!-- GROWTH_TABLE_END -->"])
    return "\n".join(lines)


def parse_existing_members_table(readme_text: str) -> dict[str, dict[str, str]]:
    """Read any existing member rows from README.md so manual PR table edits are preserved."""
    parsed: dict[str, dict[str, str]] = {}
    for member, _url, country, continent in parse_table_members(readme_text):
        if country and continent and country != "Unknown" and continent != "Unknown":
            parsed[member] = {"country": country, "continent": continent}
    return parsed


def _map_peeringdb_continent(iso_continent: str, region_continent: str) -> str:
    rc = region_continent.strip()
    if rc == "Middle East":
        return "Asia"
    if rc == "Australia":
        return "Oceania"
    if rc in {"Europe", "Asia", "North America", "South America", "Africa", "Oceania"}:
        return rc
    return iso_continent


def _lookup_peeringdb(name: str) -> tuple[str, str] | None:
    """Query PeeringDB public API by IX name; returns (Country, Continent) or None."""
    for param in ("name", "name__icontains"):
        qs = urllib.parse.urlencode({param: name, "limit": 5})
        url = f"https://www.peeringdb.com/api/ix?{qs}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OneTeraBitClub-Updater/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None
        rows = payload.get("data") or []
        if not rows:
            continue
        code = (rows[0].get("country") or "").upper()
        if code in ISO2_GEO:
            country, iso_cont = ISO2_GEO[code]
            continent = _map_peeringdb_continent(iso_cont, rows[0].get("region_continent") or "")
            return country, continent
    return None


def resolve_member_geography(name: str, url: str) -> tuple[str, str]:
    """Infer (Country, Continent) for a newly added IXP using city, PeeringDB, and ccTLD."""
    lower_name = name.lower()
    for city in sorted(CITY_GEO, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(city)}(?![a-z])", lower_name):
            return CITY_GEO[city]

    pdb = _lookup_peeringdb(name)
    if pdb:
        return pdb

    if url:
        host = urllib.parse.urlparse(url).hostname or ""
        tld = host.rsplit(".", 1)[-1].upper() if "." in host else ""
        if tld in ISO2_GEO:
            return ISO2_GEO[tld]

    return "Unknown", "Unknown"


def build_member_geography(
    members: list[tuple[str, str]],
    geo_path: Path,
    readme_text: str,
) -> list[tuple[str, str, str, str]]:
    """Return [(member, url, country, continent), ...] and update geo_path for newly resolved IXPs."""
    geo_data: dict[str, dict[str, str]] = {}
    if geo_path.exists():
        geo_data = json.loads(geo_path.read_text(encoding="utf-8"))

    table_overrides = parse_existing_members_table(readme_text)
    updated_geo = False

    rows: list[tuple[str, str, str, str]] = []
    for name, url in members:
        if name in table_overrides:
            info = table_overrides[name]
            if geo_data.get(name) != info:
                geo_data[name] = info
                updated_geo = True
        elif name in geo_data and geo_data[name].get("country") != "Unknown":
            info = geo_data[name]
        else:
            country, continent = resolve_member_geography(name, url)
            info = {"country": country, "continent": continent}
            if country != "Unknown":
                geo_data[name] = info
                updated_geo = True
        rows.append((name, url, info["country"], info["continent"]))

    if updated_geo:
        sorted_geo = dict(sorted(geo_data.items(), key=lambda kv: kv[0].lower()))
        geo_path.write_text(
            json.dumps(sorted_geo, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return rows


def render_continent_table(
    member_rows: list[tuple[str, str, str, str]],
    target_year: int,
    added_in_year: list[tuple[str, str]],
    geo_path: Path,
) -> str:
    """Render the continent summary Markdown table including additions in target_year."""
    total_counts = Counter(cont for _, _, _, cont in member_rows)

    geo_lower: dict[str, str] = {}
    if geo_path.exists():
        raw_geo = json.loads(geo_path.read_text(encoding="utf-8"))
        for k, v in raw_geo.items():
            if v.get("continent") and v["continent"] != "Unknown":
                geo_lower[k.lower()] = v["continent"]

    year_counts: Counter[str] = Counter()
    for name, url in added_in_year:
        cont = geo_lower.get(name.lower())
        if not cont:
            _, cont = resolve_member_geography(name, url)
        year_counts[cont] += 1

    all_continents = set(total_counts) | set(year_counts)
    lines = [
        "<!-- CONTINENT_TABLE_START -->",
        "",
        f"| Continent | Members | Added in {target_year} |",
        "| :--- | :---: | :---: |",
    ]
    for cont in sorted(all_continents, key=lambda c: (-total_counts[c], -year_counts[c], c)):
        lines.append(f"| {cont} | {total_counts[cont]} | {year_counts[cont]} |")
    lines.append(f"| **Total** | **{len(member_rows)}** | **{len(added_in_year)}** |")
    lines.extend(["", "<!-- CONTINENT_TABLE_END -->"])
    return "\n".join(lines)


def resolve_member_operator(
    name: str,
    url: str,
    overrides: dict[str, dict[str, str]],
) -> tuple[str, str | None]:
    """Return (organisation_name, optional_note) for an IXP."""
    entry = overrides.get(name.lower())
    if entry and entry.get("operator"):
        return entry["operator"], entry.get("note")

    lower_name = name.lower()
    for prefix, op in OPERATOR_PREFIXES:
        if lower_name.startswith(prefix):
            return op, None

    if url:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        for domain, op in OPERATOR_DOMAINS:
            if host == domain or host.endswith(f".{domain}"):
                return op, None

    return name, None


def render_operator_table(
    member_rows: list[tuple[str, str, str, str]],
    operator_path: Path,
) -> str:
    """Render the multi-IXP operators Markdown table (organisations running >= 2 IXPs)."""
    overrides: dict[str, dict[str, str]] = {}
    if operator_path.exists():
        raw = json.loads(operator_path.read_text(encoding="utf-8"))
        for k, v in raw.items():
            overrides[k.lower()] = v

    grouped: dict[str, list[str]] = defaultdict(list)
    for name, url, _country, _continent in member_rows:
        op, note = resolve_member_operator(name, url, overrides)
        label = f"{name} *({note})*" if note else name
        grouped[op].append(label)

    multi = [
        (op, ixps)
        for op, ixps in grouped.items()
        if len(ixps) >= 2
    ]
    multi.sort(key=lambda item: (-len(item[1]), item[0].lower()))

    lines = [
        "<!-- OPERATOR_TABLE_START -->",
        "",
        "| Rank | Organisation | Count | IXPs |",
        "| :---: | :--- | :---: | :--- |",
    ]
    prev_count: int | None = None
    rank = 0
    for idx, (op, ixps) in enumerate(multi, 1):
        cnt = len(ixps)
        if cnt != prev_count:
            rank = idx
            prev_count = cnt
        safe_op = op.replace("|", "\\|")
        safe_ixps = ", ".join(x.replace("|", "\\|") for x in ixps)
        lines.append(f"| {rank} | **{safe_op}** | {cnt} | {safe_ixps} |")

    lines.extend(["", "<!-- OPERATOR_TABLE_END -->"])
    return "\n".join(lines)


def render_members_table(member_rows: list[tuple[str, str, str, str]]) -> str:
    """Render the unified members Markdown table with links, country, and continent."""
    lines = [
        "<!-- MEMBERS_TABLE_START -->",
        "",
        "| Member | Country of Origin | Continent |",
        "| :--- | :--- | :--- |",
    ]
    for name, url, country, continent in member_rows:
        safe_name = name.replace("|", "\\|")
        member_cell = f"[{safe_name}]({url})" if url else safe_name
        lines.append(f"| {member_cell} | {country} | {continent} |")
    lines.extend(["", "<!-- MEMBERS_TABLE_END -->"])
    return "\n".join(lines)


def update_readme(
    readme_path: Path,
    count: int,
    table_block: str,
    continent_block: str | None,
    operator_block: str | None,
    members_block: str | None,
    update_count: bool,
    update_table: bool,
    update_geo: bool,
) -> bool:
    """Update member count, yearly growth table, and geography/operator tables in README.md."""
    text = readme_path.read_text(encoding="utf-8")
    new_text = text
    if update_count:
        new_text = COUNT_RE.sub(rf"\g<1>{count}\g<3>", new_text, count=1)
    if update_table:
        if TABLE_RE.search(new_text):
            new_text = TABLE_RE.sub(lambda _m: table_block, new_text, count=1)
        else:
            raise RuntimeError("GROWTH_TABLE markers not found in README.md")
    if update_geo:
        if continent_block is None or members_block is None:
            raise RuntimeError("Geography tables missing")
        if CONTINENT_TABLE_RE.search(new_text):
            new_text = CONTINENT_TABLE_RE.sub(lambda _m: continent_block, new_text, count=1)
        else:
            raise RuntimeError("CONTINENT_TABLE markers not found in README.md")
        if operator_block is not None and OPERATOR_TABLE_RE.search(new_text):
            new_text = OPERATOR_TABLE_RE.sub(lambda _m: operator_block, new_text, count=1)
        if MEMBERS_TABLE_RE.search(new_text):
            new_text = MEMBERS_TABLE_RE.sub(lambda _m: members_block, new_text, count=1)
            # Absorb any bulleted member entries that were added outside the table.
            new_text = re.sub(r"(?m)^\* .+\n?", "", new_text)
            new_text = re.sub(r"\n{3,}", "\n\n", new_text)
        else:
            raise RuntimeError("MEMBERS_TABLE markers not found in README.md")
    if new_text != text:
        readme_path.write_text(new_text, encoding="utf-8")
        return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--update-count", action="store_true")
    parser.add_argument("--update-table", action="store_true")
    parser.add_argument("--update-geo", action="store_true")
    args = parser.parse_args()

    repo = args.repo.resolve()
    records, current_count, added_by_year = compute_monthly_series(repo)

    for theme in ("light", "dark"):
        svg_path = repo / f"growth-{theme}.svg"
        svg_path.write_text(render_svg(records, theme), encoding="utf-8")

    if args.update_count or args.update_table or args.update_geo:
        readme_path = repo / "README.md"
        readme_text = readme_path.read_text(encoding="utf-8")
        table_block = render_yearly_table(records)
        continent_block = None
        operator_block = None
        members_block = None
        if args.update_geo:
            members = parse_members(readme_text)
            geo_path = repo / ".github" / "scripts" / "member_geography.json"
            op_path = repo / ".github" / "scripts" / "member_operators.json"
            member_rows = build_member_geography(members, geo_path, readme_text)
            target_year = records[-1]["year"]
            continent_block = render_continent_table(
                member_rows,
                target_year,
                added_by_year.get(target_year, []),
                geo_path,
            )
            operator_block = render_operator_table(member_rows, op_path)
            members_block = render_members_table(member_rows)

        update_readme(
            readme_path,
            current_count,
            table_block,
            continent_block,
            operator_block,
            members_block,
            update_count=args.update_count,
            update_table=args.update_table,
            update_geo=args.update_geo,
        )

    print(
        f"Generated growth-light.svg and growth-dark.svg "
        f"({records[0]['ym']}..{records[-1]['ym']}, {current_count} members)."
    )


if __name__ == "__main__":
    main()
