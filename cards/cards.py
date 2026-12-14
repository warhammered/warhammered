"""Builds the profile cards from live GitHub data.

    python cards.py            # refresh data from gh, redraw
    python cards.py --offline  # redraw from the cached data.json

Data comes from `gh api graphql`, so the numbers are private-inclusive: the
public API sees roughly 7,236 contributions for 2026 where gh sees 7,318.
Needs the gh CLI authenticated as the account owner, plus fonttools, brotli and
pillow. The avatar is cached under assets/ and the product marks are committed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).parent
ASSETS = HERE / "assets"
DATA = HERE / "data.json"
CONFIG = HERE / "config.json"

FONT_FILES = {
    "body": HERE / "fonts" / "DMSans-400.woff2",
    "medium": HERE / "fonts" / "DMSans-500.woff2",
    "bold": HERE / "fonts" / "DMSans-700.woff2",
    "mono": HERE / "fonts" / "JBMono-500.woff2",
    "product": HERE / "fonts" / "InstrumentSans-800.woff2",
}

GROUND = "#141414"
PANEL = "#1B1B1A"
EDGE = "#2A2A28"
INK = "#F2F1EE"
MUTED = "#8E8B83"
ACCENT = "#FACC15"
HEAT = ["#1E1E1D", "#28431F", "#3B6E29", "#559E36", "#7FC74A"]

W = 860

PROJECTS = [
    {
        "name": "BhaiCode",
        "line": "AI development workspace: browser, desktop and mobile, agent-assisted edits.",
        "url": "bhaico.de",
        "repo": None,
        "icon": "bhaicode.svg",
    },
    {
        "name": "Admium",
        "line": "Marketing system across paid media, SEO, social and CRM, with approval gates.",
        "url": "admium.wyvemedia.com",
        "repo": None,
        "wordmark": "a",
    },
    {
        "name": "Tunely",
        "line": "Playlist migration and mirroring between streaming services.",
        "url": "tunely.wyvemedia.com",
        "repo": None,
        "icon": "tunely.svg",
    },
    {
        "name": "Regravity",
        "line": "Several Google Antigravity accounts as isolated profiles, no proxy.",
        "url": "github.com/warhammered/regravity",
        "repo": "regravity",
        "icon": "regravity-56.png",
    },
]


class Font:
    def __init__(self, path: Path):
        self.font = TTFont(str(path))
        self.upm = self.font["head"].unitsPerEm
        self.glyphs = self.font.getGlyphSet()
        self.cmap = self.font.getBestCmap()
        self.hmtx = self.font["hmtx"]

    def width(self, text: str, size: float, tracking: float = 0.0) -> float:
        total = 0.0
        for ch in text:
            name = self.cmap.get(ord(ch))
            total += (self.hmtx[name][0] * size / self.upm if name else size * 0.32) + tracking
        return total - tracking if text else 0.0

    def run(self, text: str, size: float, x: float, y: float, tracking: float = 0.0) -> str:
        scale = size / self.upm
        out, cx = [], x
        for ch in text:
            name = self.cmap.get(ord(ch))
            if name is None:
                cx += size * 0.32 + tracking
                continue
            pen = SVGPathPen(self.glyphs)
            self.glyphs[name].draw(pen)
            d = pen.getCommands()
            if d:
                out.append(
                    f'<path d="{d}" transform="translate({cx:.2f} {y:.2f}) scale({scale:.5f} {-scale:.5f})"/>'
                )
            cx += self.hmtx[name][0] * scale + tracking
        return "".join(out)

    def wrap(self, text: str, size: float, max_width: float, tracking: float = 0.0) -> list[str]:
        words, lines, line = text.split(), [], ""
        for word in words:
            candidate = f"{line} {word}".strip()
            if self.width(candidate, size, tracking) <= max_width or not line:
                line = candidate
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
        return lines


def text(font: Font, s: str, size: float, x: float, y: float, fill: str, tracking: float = 0.0) -> str:
    return f'<g fill="{fill}">{font.run(s, size, x, y, tracking)}</g>'


def right_text(font: Font, s: str, size: float, x_right: float, y: float, fill: str, tracking: float = 0.0) -> str:
    return text(font, s, size, x_right - font.width(s, size, tracking), y, fill, tracking)


def shrink(path: Path, size: int) -> Path:
    """Downscale a cached raster so the SVGs stay small, and return the new path."""
    if path.suffix == ".svg":
        return path
    from PIL import Image

    if path.stat().st_size < 8000:
        return path
    out = path.with_name(f"{path.stem}-{size}.png")
    if not out.exists():
        with Image.open(path) as im:
            im = im.convert("RGBA").resize((size, size), Image.LANCZOS)
            im.save(out, optimize=True)
    return out


def data_uri(path: Path) -> str:
    mime = {
        ".png": "image/png",
        ".svg": "image/svg+xml",
        ".jpg": "image/jpeg",
        ".webp": "image/webp",
    }[path.suffix]
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def api(query: str, variables: dict) -> dict:
    """Query through the gh CLI, which is authenticated as the account owner and so
    returns contributions from private repositories too."""
    cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        cmd += ["-f", f"{key}={value}"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        sys.exit(f"gh api graphql failed: {result.stderr.strip() or result.stdout.strip()}")
    body = json.loads(result.stdout)
    if "errors" in body:
        sys.exit(f"GraphQL error: {body['errors']}")
    return body["data"]


QUERY = """
query ($from: DateTime!, $to: DateTime!) {
  user(login: "warhammered") {
    name
    login
    avatarUrl(size: 240)
    createdAt
    repositories(privacy: PUBLIC) { totalCount }
    organizations(first: 20) {
      nodes { repositories(first: 100, ownerAffiliations: OWNER, affiliations: OWNER) { nodes { stargazerCount } } }
    }
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
  everyRepo: repositoryOwner(login: "warhammered") {
    repositories(first: 100, ownerAffiliations: OWNER) {
      totalCount
      nodes { name stargazerCount }
    }
  }
  owned: repositoryOwner(login: "warhammered") {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      nodes { languages(first: 12, orderBy: { field: SIZE, direction: DESC }) { edges { size node { name color } } } }
    }
  }
  repos: repositoryOwner(login: "warhammered") {
    repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER) {
      nodes {
        name stargazerCount isFork primaryLanguage { name }
        languages(first: 12, orderBy: { field: SIZE, direction: DESC }) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def streaks(days: list[dict]) -> tuple[int, int]:
    best = run = 0
    for day in days:
        if day["contributionCount"] > 0:
            run += 1
            best = max(best, run)
        else:
            run = 0
    current = 0
    for day in reversed(days):
        if day["contributionCount"] > 0:
            current += 1
        else:
            break
    return best, current


def fetch() -> dict:
    now = datetime.now(timezone.utc)
    start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
    data = api(QUERY, {"from": start.isoformat(), "to": now.isoformat()})
    user = data["user"]
    coll = user["contributionsCollection"]
    days = [d for week in coll["contributionCalendar"]["weeks"] for d in week["contributionDays"]]
    best, current = streaks(days)
    nodes = data["repos"]["repositories"]["nodes"]
    every = data["everyRepo"]["repositories"]["nodes"]
    org_repos = [
        repo
        for org in user["organizations"]["nodes"]
        for repo in org["repositories"]["nodes"]
    ]
    star_repos = every + org_repos
    stars = sum(r["stargazerCount"] for r in star_repos)
    stars_by_repo = {n["name"]: n["stargazerCount"] for n in nodes}
    lang_bytes: dict[str, int] = {}
    lang_colour: dict[str, str] = {}
    for owned in data["owned"]["repositories"]["nodes"]:
        for edge in owned["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
            lang_colour[name] = edge["node"]["color"] or "#8E8B83"

    by_month: dict[str, int] = {}
    for day in days:
        by_month[day["date"][:7]] = by_month.get(day["date"][:7], 0) + day["contributionCount"]
    best_month_key = max(by_month, key=by_month.get) if by_month else None
    best_month = (
        datetime.strptime(best_month_key + "-01", "%Y-%m-%d").strftime("%B") if best_month_key else ""
    )
    best_day_entry = max(days, key=lambda d: d["contributionCount"]) if days else None
    best_day = (
        {
            "date": best_day_entry["date"],
            "weekday": datetime.strptime(best_day_entry["date"], "%Y-%m-%d").strftime("%A"),
            "count": best_day_entry["contributionCount"],
        }
        if best_day_entry
        else None
    )
    languages = {
        n["name"]: (n["primaryLanguage"] or {}).get("name")
        for n in data["repos"]["repositories"]["nodes"]
    }
    config = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    first = datetime.strptime(days[0]["date"], "%Y-%m-%d") if days else now
    last = datetime.strptime(days[-1]["date"], "%Y-%m-%d") if days else now
    window = f"{first.day} {first:%b} – {last.day} {last:%b} {last.year}"
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": window,
        "name": config.get("display_name", user["name"] or user["login"]),
        "login": user["login"],
        "avatar": user["avatarUrl"],
        "joined": user["createdAt"][:4],
        "location": config.get("location", "Kolkata, India"),
        "role": config.get("role", "Full-stack engineer"),
        "public_repos": len([n for n in nodes if not n["isFork"]]),
        "x_followers": config.get("x_followers"),
        "commits": coll["totalCommitContributions"],
        "prs": coll["totalPullRequestContributions"],
        "stars": stars,
        "star_repo_count": len(star_repos),
        "own_repo_count": len(every),
        "org_repo_count": len(org_repos),
        "best_streak": best,
        "current_streak": current,
        "year": now.year,
        "year_total": coll["contributionCalendar"]["totalContributions"],
        "days": days,
        "languages": languages,
        "stars_by_repo": stars_by_repo,
        "languages_bytes": dict(
            sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
        ),
        "language_colours": lang_colour,
        "best_month": best_month,
        "best_month_count": by_month.get(best_month_key, 0) if best_month_key else 0,
        "best_day": best_day,
    }


def fetch_asset(name: str, url: str, suffix: str) -> Path:
    target = ASSETS / f"{name}{suffix}"
    if not target.exists():
        req = urllib.request.Request(url, headers={"User-Agent": "profile-cards"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            target.write_bytes(resp.read())
        print(f"cached {target.name}")
    return target


def ensure_assets(data: dict) -> dict[str, Path]:
    """The avatar is fetched once and cached; the product marks are committed files,
    because two of the four marketing sites serve a broken or placeholder icon."""
    ASSETS.mkdir(parents=True, exist_ok=True)
    return {"avatar": fetch_asset("avatar", data["avatar"], ".png")}


def stats(f: dict[str, Font], data: dict) -> str:
    h = 132
    cells = [
        ("COMMITS", f'{data["commits"]:,}', "this year"),
        ("PULL REQUESTS", f'{data["prs"]:,}', "this year"),
    ]
    parts = [f'<rect x="0.5" y="0.5" width="{W - 1}" height="{h - 1}" rx="2" fill="{GROUND}" stroke="{EDGE}"/>']
    col = W / len(cells)
    for i, (label, value, sub) in enumerate(cells):
        x = col * i + 36
        if i:
            parts.append(f'<rect x="{col * i:.1f}" y="24" width="1" height="{h - 48}" fill="{EDGE}"/>')
        parts.append(text(f["mono"], label, 10, x, 40, MUTED, 1.6))
        parts.append(text(f["bold"], value, 44, x, 88, INK, -1.2))
        parts.append(text(f["body"], sub, 13, x, 108, MUTED))
    parts.append(right_text(f["mono"], data["window"], 9, W - 36, h - 16, MUTED, 0.8))
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="GitHub stats">{"".join(parts)}</svg>'


def projects(f: dict[str, Font], data: dict, icons: dict[str, Path]) -> str:
    pad, gap = 14, 12
    card_w = (W - pad * 2 - gap) / 2
    card_h = 138
    h = pad * 2 + card_h * 2 + gap + 34
    parts = [f'<rect x="0.5" y="0.5" width="{W - 1}" height="{h - 1}" rx="2" fill="{GROUND}" stroke="{EDGE}"/>']
    parts.append(text(f["mono"], "PROJECTS", 10, pad + 12, 24, MUTED, 1.8))
    top = 34
    for i, project in enumerate(PROJECTS):
        cx = pad + (i % 2) * (card_w + gap)
        cy = top + (i // 2) * (card_h + gap)
        parts.append(
            f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{card_w:.1f}" height="{card_h}" rx="2" fill="{PANEL}" stroke="{EDGE}"/>'
        )
        icon_x, icon_y = cx + 16, cy + 16
        if project.get("wordmark"):
            # Admium's mark is its wordmark: lowercase, extra bold, emerald dot on the baseline.
            glyph = project["wordmark"]
            size = 24
            tracking = -size * 0.045
            gw = f["product"].width(glyph, size, tracking)
            dot = round(size * 0.288, 2)
            dot_gap = round(size * 0.058, 2)
            group_w = gw + dot_gap + dot
            gx = icon_x + (26 - group_w) / 2
            baseline = icon_y + 23
            parts.append(text(f["product"], glyph, size, gx, baseline, INK, tracking))
            parts.append(
                f'<circle cx="{gx + gw + dot_gap + dot / 2:.2f}" cy="{baseline - dot / 2:.2f}" r="{dot / 2:.2f}" fill="#10B981"/>'
            )
        else:
            parts.append(
                f'<image href="{data_uri(ASSETS / project["icon"])}" x="{icon_x:.1f}" y="{icon_y}" width="26" height="26"/>'
            )
        parts.append(text(f["bold"], project["name"], 19, cx + 54, cy + 36, INK, -0.4))
        lines = f["body"].wrap(project["line"], 13.5, card_w - 32)[:2]
        for j, line in enumerate(lines):
            parts.append(text(f["body"], line, 13.5, cx + 16, cy + 66 + j * 19, MUTED))
        meta = [project["url"]]
        parts.append(text(f["mono"], "  ·  ".join(meta), 10.5, cx + 16, cy + card_h - 16, MUTED, 0.4))
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="Projects">{"".join(parts)}</svg>'


def activity(f: dict[str, Font], data: dict) -> str:
    days = data["days"]
    weeks: list[list[dict]] = []
    week: list[dict] = []
    for day in days:
        date = datetime.strptime(day["date"], "%Y-%m-%d")
        if date.weekday() == 6 and week:
            weeks.append(week)
            week = []
        week.append(day)
    if week:
        weeks.append(week)

    counts = sorted(d["contributionCount"] for d in days if d["contributionCount"] > 0)
    q = [counts[int(len(counts) * p)] for p in (0.25, 0.5, 0.75)] if counts else [1, 2, 3]

    def bucket_of(c: int) -> int:
        if c == 0:
            return 0
        if c <= q[0]:
            return 1
        if c <= q[1]:
            return 2
        if c <= q[2]:
            return 3
        return 4

    cell, space = 11, 3
    step = cell + space
    grid_x, grid_y = 40, 76
    grid_w = len(weeks) * step - space
    h = 236

    parts = [f'<rect x="0.5" y="0.5" width="{W - 1}" height="{h - 1}" rx="2" fill="{GROUND}" stroke="{EDGE}"/>']
    parts.append(text(f["mono"], "ACTIVITY", 10, 36, 30, MUTED, 1.8))
    parts.append(text(f["body"], f'{data["year_total"]:,} contributions in {data["year"]}', 15, 36, 52, INK))
    parts.append(right_text(f["mono"], data["window"], 9, W - 36, 30, MUTED, 0.8))

    seen = set()
    for i, week in enumerate(weeks):
        month = datetime.strptime(week[0]["date"], "%Y-%m-%d").strftime("%b").upper()
        if month not in seen:
            seen.add(month)
            if i * step + grid_x < grid_x + grid_w - 24:
                parts.append(text(f["mono"], month, 9, grid_x + i * step, grid_y - 8, MUTED, 0.8))

    for i, week in enumerate(weeks):
        for day in week:
            d = datetime.strptime(day["date"], "%Y-%m-%d")
            x = grid_x + i * step
            y = grid_y + d.weekday() * step
            parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="{HEAT[bucket_of(day["contributionCount"])]}"/>')

    stats_row = [("CURRENT STREAK", f'{data["current_streak"]} days')]
    for i, (label, value) in enumerate(stats_row):
        x = 36 + i * 200
        parts.append(text(f["mono"], label, 9, x, h - 44, MUTED, 1.4))
        parts.append(text(f["bold"], value, 18, x, h - 22, INK))

    lx = W - 36 - (5 * 14) - 46
    parts.append(right_text(f["mono"], "LESS", 9, lx - 8, h - 22, MUTED, 0.9))
    for i in range(5):
        parts.append(f'<rect x="{lx + i * 14}" y="{h - 32}" width="11" height="11" fill="{HEAT[i]}"/>')
    parts.append(text(f["mono"], "MORE", 9, lx + 5 * 14 + 8, h - 22, MUTED, 0.9))
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="Contribution activity">{"".join(parts)}</svg>'



def bento(f: dict[str, Font], data: dict, icons: dict[str, Path]) -> str:
    pad, gap = 14, 10
    cols = 4
    col_w = (W - pad * 2 - gap * (cols - 1)) / cols

    def block(x: float, y: float, w: float, h: float) -> str:
        return (
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="2" '
            f'fill="{PANEL}" stroke="{EDGE}"/>'
        )

    row1, row2, row3, row4 = 100, 88, 96, 54
    h = pad * 2 + row1 + row2 + row3 + row4 + gap * 3
    y1 = pad
    y2 = y1 + row1 + gap
    y3 = y2 + row2 + gap
    y4 = y3 + row3 + gap

    parts = [f'<rect x="0.5" y="0.5" width="{W - 1}" height="{h - 1}" rx="2" fill="{GROUND}" stroke="{EDGE}"/>']

    # header: avatar, the year, the handle
    hw = col_w * 2 + gap
    parts.append(block(pad, y1, hw, row1))
    parts.append(f'<clipPath id="bento-avatar"><circle cx="{pad + 22 + 21}" cy="{y1 + 50}" r="21"/></clipPath>')
    parts.append(
        f'<image href="{data_uri(icons["avatar"])}" x="{pad + 22}" y="{y1 + 29}" width="42" height="42" clip-path="url(#bento-avatar)"/>'
    )
    parts.append(text(f["bold"], str(data["year"]), 40, pad + 78, y1 + 62, INK, -1.6))
    parts.append(text(f["mono"], f'@{data["login"]}', 10, pad + 80, y1 + 82, MUTED, 0.8))
    parts.append(right_text(f["mono"], data["window"], 9, pad + hw - 16, y1 + 20, MUTED, 0.8))
    parts.append(text(f["mono"], "YEAR IN REVIEW", 9, pad + 22, y1 + 20, MUTED, 1.8))

    # commits
    cx = pad + hw + gap
    parts.append(block(cx, y1, col_w, row1))
    parts.append(text(f["mono"], "COMMITS", 9, cx + 16, y1 + 26, MUTED, 1.6))
    parts.append(text(f["bold"], f'{data["commits"]:,}', 34, cx + 16, y1 + 72, INK, -1.4))

    # best streak
    sx = cx + col_w + gap
    parts.append(block(sx, y1, col_w, row1))
    parts.append(text(f["mono"], "BEST STREAK", 9, sx + 16, y1 + 26, MUTED, 1.6))
    parts.append(text(f["bold"], str(data["best_streak"]), 34, sx + 16, y1 + 72, INK, -1.4))
    parts.append(text(f["body"], "days in a row", 11, sx + 16 + f["bold"].width(str(data["best_streak"]), 34, -1.4) + 8, y1 + 72, MUTED))

    # busiest month / busiest day / stars
    cells = [
        ("BUSIEST MONTH", data["best_month"], f'{data["best_month_count"]:,} contributions'),
        ("PULL REQUESTS", f'{data["prs"]:,}', "opened this year"),
        (
            "REPOSITORIES",
            f'{data["star_repo_count"]}',
            f'{data["own_repo_count"]} own, {data["org_repo_count"]} in orgs',
        ),
    ]
    tile_w = (W - pad * 2 - gap * 2) / 3
    for i, (label, value, caption) in enumerate(cells):
        bx = pad + i * (tile_w + gap)
        parts.append(block(bx, y2, tile_w, row2))
        parts.append(text(f["mono"], label, 9, bx + 16, y2 + 26, MUTED, 1.6))
        parts.append(text(f["bold"], value, 21, bx + 16, y2 + 58, INK, -0.6))
        parts.append(text(f["body"], caption, 11, bx + 16, y2 + 76, MUTED))

    # languages: one proportional bar, real byte counts, forks excluded
    parts.append(block(pad, y3, W - pad * 2, row3))
    parts.append(text(f["mono"], "TOP LANGUAGES", 9, pad + 16, y3 + 24, MUTED, 1.6))
    parts.append(text(f["body"], "by bytes across owned repositories", 11, pad + 132, y3 + 24, MUTED))
    total = sum(data["languages_bytes"].values()) or 1
    bar_x, bar_y, bar_w, bar_h = pad + 16, y3 + 36, W - pad * 2 - 32, 8
    tints = ["#EDE7D9", "#FACC15", "#6C86A8", "#5E8C61", "#B5766F"]
    top5 = list(data["languages_bytes"].items())[:5]
    raw = [bar_w * size / total for _, size in top5]
    MIN_SEG = 16.0
    widths = [max(w, MIN_SEG) for w in raw]
    scale = bar_w / sum(widths)
    widths = [w * scale for w in widths]
    x = bar_x
    for i, seg in enumerate(widths):
        parts.append(f'<rect x="{x:.1f}" y="{bar_y}" width="{seg:.1f}" height="{bar_h}" fill="{tints[i]}"/>')
        x += seg
    legend_x = pad + 16
    step = (W - pad * 2 - 32) / len(top5)
    for i, (name, size) in enumerate(top5):
        share = 100 * size / total
        lx = legend_x + i * step
        parts.append(f'<rect x="{lx:.1f}" y="{y3 + 60}" width="7" height="7" fill="{tints[i]}"/>')
        parts.append(text(f["mono"], f'{name} {share:.0f}%', 9.5, lx + 12, y3 + 67, MUTED, 0.3))

    # one strip of the year, a week per cell
    parts.append(block(pad, y4, W - pad * 2, row4))
    parts.append(text(f["mono"], "EVERY WEEK", 9, pad + 16, y4 + 20, MUTED, 1.6))
    weeks: dict[str, int] = {}
    for day in data["days"]:
        week_key = day["date"][:10]
        weeks_key = datetime.strptime(day["date"], "%Y-%m-%d").strftime("%Y-%W")
        weeks[weeks_key] = weeks.get(weeks_key, 0) + day["contributionCount"]
    ordered = [weeks[k] for k in sorted(weeks)]
    top_week = max(ordered) if ordered else 1
    strip_x, strip_y, strip_h = pad + 100, y4 + 14, 26
    cell_w = (W - pad * 2 - 116) / max(len(ordered), 1)
    for i, count in enumerate(ordered):
        level = HEAT[0] if count == 0 else HEAT[min(4, 1 + int((count / max(top_week, 1)) * 3.999))]
        parts.append(
            f'<rect x="{strip_x + i * cell_w:.1f}" y="{strip_y}" width="{max(cell_w - 1.5, 1):.1f}" height="{strip_h}" fill="{level}"/>'
        )
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="2026 in review">{"".join(parts)}</svg>'


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="redraw from cached data.json")
    args = parser.parse_args()

    if args.offline:
        data = json.loads(DATA.read_text())
    else:
        data = fetch()
        DATA.write_text(json.dumps(data, indent=2) + "\n")

    icons = {k: shrink(v, 184) for k, v in ensure_assets(data).items()}
    fonts = {name: Font(path) for name, path in FONT_FILES.items()}


    (HERE / "bento.svg").write_text(bento(fonts, data, icons))
    (HERE / "projects.svg").write_text(projects(fonts, data, icons))
    (HERE / "activity.svg").write_text(activity(fonts, data))
    print("wrote bento.svg projects.svg activity.svg")


if __name__ == "__main__":
    main()
