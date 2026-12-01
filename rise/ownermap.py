"""Owner and investor map: a network of owners, teams, leagues and owners' other holdings.

Built only from the owners and teams tables. `other_holdings` is written "League: Name; League: Name".
"""

from __future__ import annotations

import pandas as pd


def parse_holdings(text) -> list[tuple[str | None, str]]:
    """'NBA: Team A; NWSL: Team B' -> [('NBA', 'Team A'), ('NWSL', 'Team B')]. Blank -> []."""
    if not isinstance(text, str) or not text.strip():
        return []
    out = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            league, name = part.split(":", 1)
            out.append((league.strip() or None, name.strip()))
        else:
            out.append((None, part))
    return out


def build_edges(owners: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    """One row per link: owner→team (from owners), team→league, owner→other holding, holding→league."""
    cols = ["from", "from_kind", "to", "to_kind", "relation", "label", "source_url"]
    rows = []
    if owners.empty:
        return pd.DataFrame(columns=cols)
    t = teams.set_index("id") if not teams.empty else pd.DataFrame(columns=["name", "league"])
    for _, o in owners.iterrows():
        team = t.loc[o["team_id"]] if o["team_id"] in t.index else None
        if team is not None:
            rows.append({"from": o["owner_or_group"], "from_kind": "owner", "to": team["name"], "to_kind": "team",
                         "relation": o["role"] or "owner", "label": o["label"], "source_url": o["source_url"]})
            if isinstance(team["league"], str) and team["league"]:
                rows.append({"from": team["name"], "from_kind": "team", "to": team["league"], "to_kind": "league",
                             "relation": "plays in", "label": team["label"], "source_url": team["source_url"]})
        for league, name in parse_holdings(o.get("other_holdings")):
            rows.append({"from": o["owner_or_group"], "from_kind": "owner", "to": name, "to_kind": "other holding",
                         "relation": "also holds", "label": o["label"], "source_url": o["source_url"]})
            if league:
                rows.append({"from": name, "from_kind": "other holding", "to": league, "to_kind": "league",
                             "relation": "plays in", "label": o["label"], "source_url": o["source_url"]})
    return pd.DataFrame(rows, columns=cols).drop_duplicates(subset=["from", "to", "relation"]).reset_index(drop=True)


def connectors(edges: pd.DataFrame) -> pd.DataFrame:
    """Owners linked to more than one team/holding, with the leagues they reach."""
    cols = ["owner", "holdings", "leagues", "holding_count"]
    if edges.empty:
        return pd.DataFrame(columns=cols)
    own = edges[edges["from_kind"] == "owner"]
    league_of = edges[edges["to_kind"] == "league"].groupby("from")["to"].agg(lambda s: sorted(set(s)))
    rows = []
    for owner, g in own.groupby("from"):
        holdings = sorted(set(g["to"]))
        leagues = sorted({l for h in holdings for l in league_of.get(h, [])})
        if len(holdings) > 1:
            rows.append({"owner": owner, "holdings": ", ".join(holdings), "leagues": ", ".join(leagues),
                         "holding_count": len(holdings)})
    return pd.DataFrame(rows, columns=cols).sort_values("holding_count", ascending=False).reset_index(drop=True)


_STYLE = {
    "owner": 'shape=box, style="rounded,filled", fillcolor="#fff8ea", color="#e9a23b"',
    "team": 'shape=box, style="rounded,filled", fillcolor="#eef7f6", color="#2a9d8f"',
    "other holding": 'shape=box, style="rounded,filled,dashed", fillcolor="#f5f6f8", color="#5c6378"',
    "league": 'shape=ellipse, style=filled, fillcolor="#14213d", fontcolor=white, color="#14213d"',
}


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_dot(edges: pd.DataFrame) -> str:
    lines = ["graph G {", "  rankdir=LR;", '  bgcolor="transparent";',
             '  node [fontname="Helvetica", fontsize=11, fontcolor="#2b3750"];',
             '  edge [fontname="Helvetica", fontsize=9, color="#b9d1f0", fontcolor="#dfe3ea"];']
    kinds: dict[str, str] = {}
    for _, e in edges.iterrows():
        kinds.setdefault(e["from"], e["from_kind"])
        kinds.setdefault(e["to"], e["to_kind"])
    for name, kind in kinds.items():
        lines.append(f"  {_q(name)} [{_STYLE[kind]}];")
    for _, e in edges.iterrows():
        style = ' style=dashed' if e["label"] != "Confirmed" else ""
        label = "" if e["relation"] == "plays in" else f' label={_q(e["relation"])}'
        lines.append(f"  {_q(e['from'])} -- {_q(e['to'])} [{(label + style).strip()}];")
    lines.append("}")
    return "\n".join(lines)
