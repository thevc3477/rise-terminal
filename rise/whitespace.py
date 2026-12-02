"""Category whitespace: which sponsor categories each team has a partner in, on the public record.

Everything here is built from deals already in RISE. "None on record" means RISE has found no public announcement of a
partner in that category. It is not proof that the category is open: teams do not publish complete partner lists
anywhere RISE is allowed to collect from. So every "none on record" is an ESTIMATE, and each team carries a coverage note.
"""

from __future__ import annotations

import pandas as pd

from .tables import INDUSTRIES

# categories a brand would actually shop for; "sports leagues" and "other" are not sponsor categories
CATEGORIES = [i for i in INDUSTRIES if i not in ("sports leagues", "other", "media & broadcasting")]
CAVEAT = ("“None on record” means RISE has found no public announcement of a partner in that category. It is not proof the "
          "category is open: a team may have a partner it never announced, or one RISE has not found yet.")


def team_grid(deals: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    """One row per (team, category): the partners on record (empty list = none on record)."""
    td = deals[deals["team_id"].notna()] if not deals.empty else deals
    rows = []
    for _, t in teams.iterrows():
        mine = td[td["team_id"] == t["id"]]
        for cat in CATEGORIES:
            hit = mine[mine["industry"] == cat]
            rows.append({"team_id": t["id"], "team": t["name"], "category": cat,
                         "partners": sorted(hit["partner"].unique()), "n": int(hit["partner"].nunique())})
    return pd.DataFrame(rows)


def league_partners(deals: pd.DataFrame) -> dict:
    """{category: [league-level partners]}. A league partner can limit what a team may sell in that category."""
    ld = deals[deals["team_id"].isna()] if not deals.empty else deals
    return {cat: sorted(ld[ld["industry"] == cat]["partner"].unique()) for cat in CATEGORIES}


def category_summary(grid: pd.DataFrame, league: dict, athlete_deals: pd.DataFrame = None) -> pd.DataFrame:
    """Per category: how many teams have a partner on record, which do not, league partners, brands active with athletes."""
    n_teams = grid["team_id"].nunique()
    out = []
    for cat, g in grid.groupby("category", sort=False):
        with_ = g[g["n"] > 0]
        brands = sorted({p for ps in with_["partners"] for p in ps})
        ath = []
        if athlete_deals is not None and not athlete_deals.empty:
            ath = sorted(set(athlete_deals[athlete_deals["industry"] == cat]["brand"].dropna()) - set(brands) - set(league.get(cat, [])))
        out.append({"category": cat, "teams_with": int(len(with_)), "teams_total": int(n_teams),
                    "teams_without": sorted(g[g["n"] == 0]["team"]), "team_brands": brands,
                    "league_partners": league.get(cat, []), "athlete_only_brands": ath})
    return pd.DataFrame(out).sort_values(["teams_with", "category"]).reset_index(drop=True)


def team_view(team_id: str, grid: pd.DataFrame, summary: pd.DataFrame) -> pd.DataFrame:
    """For one team: each category, its partners on record, and how many other teams have one."""
    mine = grid[grid["team_id"] == team_id].merge(summary[["category", "teams_with", "league_partners", "athlete_only_brands"]], on="category")
    mine["others_with"] = mine["teams_with"] - (mine["n"] > 0).astype(int)
    mine["status"] = mine["n"].map(lambda n: "partner on record" if n else "none on record")
    return mine.sort_values(["n", "others_with"], ascending=[True, False]).reset_index(drop=True)


def coverage(deals: pd.DataFrame, teams: pd.DataFrame, notes: pd.DataFrame = None) -> pd.DataFrame:
    """How much RISE knows about each team's sponsors: deals on record, plus the researcher's rating when there is one."""
    td = deals[deals["team_id"].notna()] if not deals.empty else deals
    n = td.groupby("team_id")["partner"].nunique()
    out = teams[["id", "name"]].rename(columns={"id": "team_id", "name": "team"}).copy()
    out["deals_on_record"] = out["team_id"].map(n).fillna(0).astype(int)
    out["rating"] = out["deals_on_record"].map(lambda k: "thin" if k < 3 else ("partial" if k < 8 else "fuller"))
    out["why"] = ""
    if notes is not None and not notes.empty:
        r = dict(zip(notes["team_id"], notes["rating"]))
        w = dict(zip(notes["team_id"], notes["why"]))
        out["rating"] = [r.get(t, x) for t, x in zip(out["team_id"], out["rating"])]
        out["why"] = out["team_id"].map(w).fillna("")
    return out
