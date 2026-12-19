#!/usr/bin/env python3
"""Generate light/dark growth SVG charts from OneTeraBitClub git history."""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape


PR_MERGE_RE = re.compile(r"Merge pull request #(\d+)")
COUNT_RE = re.compile(r'(The "1 TeraBit Club" currently consists of )(\d+)( members\.)')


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


def parse_members(readme_text: str) -> list[tuple[str, str]]:
    """Extract (name, url) tuples from bulleted member entries in README.md."""
    entries: list[tuple[str, str]] = []
    for raw in readme_text.splitlines():
        line = raw.strip()
        if not line.startswith("* "):
            continue
        body = line[2:].strip()
        if ":" in body:
            name, url = body.split(":", 1)
            entries.append((name.strip(), url.strip()))
        else:
            entries.append((body, ""))
    return entries


def normalize_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def diff_commit_members(
    prev: list[tuple[str, str]],
    curr: list[tuple[str, str]],
) -> tuple[int, int]:
    """Return (added_count, removed_count), pairing renames and URL updates."""
    prev_set = set(prev)
    curr_set = set(curr)
    added = [e for e in curr if e not in prev_set]
    removed = [e for e in prev if e not in curr_set]

    if not added or not removed:
        return len(added), len(removed)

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

    # 3. Pair remaining 1-to-1 replacements within the same commit (e.g. renames/splits).
    rem_left = [i for i, used in enumerate(rem_used) if not used]
    add_left = [j for j, used in enumerate(add_used) if not used]
    paired_remaining = min(len(rem_left), len(add_left))

    net_added = len(add_left) - paired_remaining
    net_removed = len(rem_left) - paired_remaining
    return net_added, net_removed


def compute_monthly_series(repo: Path) -> tuple[list[dict], int]:
    """Compute monthly growth records from git history and return (records, current_count)."""
    commits = git_commits(repo)
    monthly: dict[str, dict[str, int]] = defaultdict(lambda: {"pr": 0, "direct": 0, "rem": 0})
    prev_entries: list[tuple[str, str]] = []
    first_ym: str | None = None
    last_ym: str | None = None

    for sha, iso_date, subject in commits:
        ym = iso_date[:7]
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
        added_n, removed_n = diff_commit_members(prev_entries, curr_entries)
        if added_n or removed_n:
            is_pr = bool(PR_MERGE_RE.search(subject))
            if is_pr:
                monthly[ym]["pr"] += added_n
            else:
                monthly[ym]["direct"] += added_n
            monthly[ym]["rem"] += removed_n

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
        added = ev["pr"] + ev["direct"]
        cum_total += added - ev["rem"]
        records.append(
            {
                "ym": ym,
                "year": y,
                "month": m,
                "pr": ev["pr"],
                "direct": ev["direct"],
                "added": added,
                "rem": ev["rem"],
                "cum": cum_total,
            }
        )
        m += 1
        if m > 12:
            m = 1
            y += 1

    return records, len(prev_entries)


THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#656d76",
        "grid": "#d8dee4",
        "line": "#0969da",
        "pr": "#1a7f37",
        "direct": "#8250df",
        "pill_bg": "#f6f8fa",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "grid": "#30363d",
        "line": "#58a6ff",
        "pr": "#3fb950",
        "direct": "#a371f7",
        "pill_bg": "#161b22",
    },
}


def render_svg(records: list[dict], theme_name: str) -> str:
    t = THEMES[theme_name]
    W, H = 820, 320
    pad_l, pad_r, pad_t, pad_b = 50, 50, 62, 46
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    total_members = records[-1]["cum"]
    total_pr = sum(r["pr"] for r in records)
    total_direct = sum(r["direct"] for r in records)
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
        f'<text x="{W-20}" y="28" text-anchor="end" font-size="12" fill="{t["muted"]}">{total_members} members · {total_pr} via PR · {total_direct} direct · -{total_rem} removed</text>',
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

    # Stacked monthly bars
    base_y = pad_t + plot_h
    bw = max(4.0, step_x - 3.0)
    for i, r in enumerate(records):
        bx = pad_l + i * step_x + (step_x - bw) / 2
        h_pr = (r["pr"] / max_bar) * plot_h
        h_dir = (r["direct"] / max_bar) * plot_h
        if r["pr"] > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{base_y - h_pr:.1f}" width="{bw:.1f}" height="{h_pr:.1f}" rx="1.5" fill="{t["pr"]}" fill-opacity="0.9"/>'
            )
        if r["direct"] > 0:
            parts.append(
                f'<rect x="{bx:.1f}" y="{base_y - h_pr - h_dir:.1f}" width="{bw:.1f}" height="{h_dir:.1f}" rx="1.5" fill="{t["direct"]}" fill-opacity="0.88"/>'
            )
        if r["added"] >= 4:
            top_y = base_y - h_pr - h_dir - 4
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
            f'<rect x="230" y="{ly - 9}" width="10" height="10" rx="2" fill="{t["pr"]}"/>',
            f'<text x="245" y="{ly}" font-size="12" fill="{t["muted"]}">Added via PR (right axis)</text>',
            f'<rect x="420" y="{ly - 9}" width="10" height="10" rx="2" fill="{t["direct"]}"/>',
            f'<text x="435" y="{ly}" font-size="12" fill="{t["muted"]}">Added via direct commit (right axis)</text>',
        ]
    )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def update_readme_count(readme_path: Path, count: int) -> bool:
    """Ensure README.md member count matches actual bulleted members."""
    text = readme_path.read_text(encoding="utf-8")
    new_text = COUNT_RE.sub(rf"\g<1>{count}\g<3>", text, count=1)
    if new_text != text:
        readme_path.write_text(new_text, encoding="utf-8")
        return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--update-count", action="store_true")
    args = parser.parse_args()

    repo = args.repo.resolve()
    records, current_count = compute_monthly_series(repo)

    for theme in ("light", "dark"):
        svg_path = repo / f"growth-{theme}.svg"
        svg_path.write_text(render_svg(records, theme), encoding="utf-8")

    if args.update_count:
        update_readme_count(repo / "README.md", current_count)

    print(
        f"Generated growth-light.svg and growth-dark.svg "
        f"({records[0]['ym']}..{records[-1]['ym']}, {current_count} members)."
    )


if __name__ == "__main__":
    main()
