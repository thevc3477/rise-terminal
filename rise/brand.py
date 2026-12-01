"""Team badges. A badge is the team's abbreviation on its main colour.

Official logos are trademarks and RISE does not download them. If you have permission to use a team's
logo, save it in the `logos` folder (next to app.py) named after the abbreviation, for example
`logos/CHI.png` or `logos/CHI.svg`, and the app shows that file instead of the badge.

Colours are close approximations for display only; they are not data and carry no source.
"""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGO_DIR = ROOT / "logos"

# team id -> (abbreviation, background, text, ring)
TEAM_STYLE = {
    "T-ATL": ("ATL", "#E31837", "#ffffff", "#8fc1ea"),
    "T-CHI": ("CHI", "#5091CD", "#0b1a2b", "#FFD520"),
    "T-CON": ("CON", "#F05023", "#ffffff", "#0A2240"),
    "T-DAL": ("DAL", "#002B5C", "#C4D600", "#C4D600"),
    "T-GSV": ("GSV", "#B38FCF", "#2b3750", "#2b3750"),
    "T-IND": ("IND", "#002D62", "#FFD520", "#E03A3E"),
    "T-LVA": ("LVA", "#1b1b1b", "#d9dadb", "#C8102E"),
    "T-LAS": ("LAS", "#552583", "#FFC72C", "#FFC72C"),
    "T-MIN": ("MIN", "#0C2340", "#78BE20", "#78BE20"),
    "T-NYL": ("NYL", "#6ECEB2", "#0b1a17", "#0b1a17"),
    "T-PHX": ("PHX", "#3C286E", "#F2A65A", "#E56020"),
    "T-SEA": ("SEA", "#2C5234", "#FEE11A", "#FEE11A"),
    "T-WAS": ("WAS", "#0C2340", "#ffffff", "#C8102E"),
    "T-POR": ("POR", "#C8102E", "#ffffff", "#f4b6c2"),
    "T-TOR": ("TOR", "#6F263D", "#ffffff", "#7FA9D9"),
}
DEFAULT = ("", "#55678c", "#edca85", "#e2b354")
_MIME = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def initials(name: str, n: int = 2) -> str:
    parts = [p for p in "".join(c if c.isalnum() or c == " " else " " for c in str(name).split("(")[0]).split() if p]
    return "".join(p[0] for p in parts[:n]).upper() if parts else "?"


def style_for(team_id, name: str = "") -> tuple:
    s = TEAM_STYLE.get(team_id)
    if s:
        return s
    return (initials(name, 3),) + DEFAULT[1:]


@lru_cache(maxsize=64)
def _logo_data_uri(abbr: str, stamp: float) -> str | None:   # stamp = folder mtime, so new files are picked up
    for ext, mime in _MIME.items():
        f = LOGO_DIR / f"{abbr}{ext}"
        if f.exists() and f.stat().st_size < 2_000_000:
            return f"data:{mime};base64," + base64.b64encode(f.read_bytes()).decode()
    return None


def badge(team_id, name: str = "", size: int = 44) -> str:
    """HTML for a team's badge (or its logo file if one was added)."""
    abbr, bg, fg, ring = style_for(team_id, name)
    if LOGO_DIR.exists():
        uri = _logo_data_uri(abbr, LOGO_DIR.stat().st_mtime)
        if uri:
            return (f'<img src="{uri}" alt="{name}" style="width:{size}px;height:{size}px;object-fit:contain;'
                    f'flex:none;vertical-align:middle">')
    return (f'<span aria-hidden="true" style="display:inline-flex;flex:none;width:{size}px;height:{size}px;border-radius:50%;'
            f'background:{bg};color:{fg};border:2px solid {ring};align-items:center;justify-content:center;'
            f"font-family:'Montserrat',sans-serif;font-weight:700;font-size:{max(9, int(size * .3))}px;"
            f'letter-spacing:.02em;vertical-align:middle">{abbr}</span>')


def avatar(name: str, team_id=None, size: int = 44) -> str:
    """HTML for a person's initials on their team's colour."""
    _, bg, fg, ring = style_for(team_id) if team_id in TEAM_STYLE else DEFAULT
    return (f'<span aria-hidden="true" style="display:inline-flex;flex:none;width:{size}px;height:{size}px;border-radius:12px;'
            f'background:{bg};color:{fg};border:2px solid {ring};align-items:center;justify-content:center;'
            f"font-family:'Montserrat',sans-serif;font-weight:700;font-size:{max(10, int(size * .34))}px;"
            f'vertical-align:middle">{initials(name)}</span>')


# ---------------------------------------------------------------- photos and logos by link
# data/images.csv lists a picture for a team or athlete (from each one's Wikipedia page) and data/brand_domains.csv lists
# each brand's website. Pictures are shown by link; RISE does not copy or store the image files.
IMAGES_CSV = ROOT / "data" / "images.csv"
DOMAINS_CSV = ROOT / "data" / "brand_domains.csv"


@lru_cache(maxsize=4)
def _csv_map(path: str, key: str, val: str, stamp: float) -> dict:
    import csv
    out = {}
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if (r.get(key) or "").strip() and (r.get(val) or "").strip():
                    out[r[key].strip()] = r[val].strip()
    except Exception:  # noqa: BLE001
        pass
    return out


def image_for(name: str) -> str | None:
    """Link to a picture for a team or athlete, when one is on file."""
    if not IMAGES_CSV.exists() or not isinstance(name, str):
        return None
    return _csv_map(str(IMAGES_CSV), "entity", "image_url", IMAGES_CSV.stat().st_mtime).get(name)


def image_page(name: str) -> str | None:
    if not IMAGES_CSV.exists() or not isinstance(name, str):
        return None
    return _csv_map(str(IMAGES_CSV), "entity", "page_url", IMAGES_CSV.stat().st_mtime).get(name)


def brand_logo(brand: str, size: int = 28) -> str:
    """A brand's logo, taken from its own website's icon. Falls back to initials on a tile."""
    dom = _csv_map(str(DOMAINS_CSV), "brand", "domain", DOMAINS_CSV.stat().st_mtime).get(brand) if DOMAINS_CSV.exists() and isinstance(brand, str) else None
    tile = (f'display:inline-flex;flex:none;width:{size}px;height:{size}px;border-radius:{max(4, size // 5)}px;background:#ffffff;'
            'align-items:center;justify-content:center;vertical-align:middle;overflow:hidden')
    if dom:
        return (f'<span style="{tile}"><img src="https://www.google.com/s2/favicons?domain={dom}&sz=64" alt="" '
                f'style="width:{int(size * .78)}px;height:{int(size * .78)}px;object-fit:contain"></span>')
    return (f'<span aria-hidden="true" style="{tile};background:#55678c;color:#edca85;font-weight:700;'
            f"font-family:'Montserrat',sans-serif;font-size:{max(9, int(size * .36))}px\">{initials(brand)}</span>")


_plain_badge, _plain_avatar = badge, avatar


def badge(team_id, name: str = "", size: int = 44) -> str:     # noqa: F811
    """A team's logo when one is on file (a file in logos/ wins, then the picture link), else its colour badge."""
    abbr = style_for(team_id, name)[0]
    if LOGO_DIR.exists() and _logo_data_uri(abbr, LOGO_DIR.stat().st_mtime):
        return _plain_badge(team_id, name, size)
    img = image_for(name)
    if img:
        return (f'<span style="display:inline-flex;flex:none;width:{size}px;height:{size}px;border-radius:50%;background:#ffffff;'
                f'align-items:center;justify-content:center;vertical-align:middle;overflow:hidden"><img src="{img}" alt="{name}" '
                f'style="width:{int(size * .82)}px;height:{int(size * .82)}px;object-fit:contain"></span>')
    return _plain_badge(team_id, name, size)


def avatar(name: str, team_id=None, size: int = 44) -> str:     # noqa: F811
    """An athlete's photo when one is on file, else her initials on her team's colour."""
    img = image_for(name)
    if img:
        ring = style_for(team_id)[3] if team_id in TEAM_STYLE else DEFAULT[3]
        return (f'<span style="display:inline-block;flex:none;width:{size}px;height:{size}px;border-radius:50%;border:2px solid {ring};'
                f"background:#2b3750 url('{img}') center 18%/cover no-repeat;vertical-align:middle\" role=\"img\" aria-label=\"{name}\"></span>")
    return _plain_avatar(name, team_id, size)
