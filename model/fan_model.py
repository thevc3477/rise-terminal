"""Fan interest model: one question, answered honestly.

QUESTION
    Over the next 7 days, how many times a day will people look up this team or athlete on Wikipedia,
    compared with the last 7 days?

WHY THIS QUESTION
    It is the only thing in RISE with enough history to test a prediction: about 10,000 daily counts for 57
    teams and athletes. The model also sees the game calendar (dates only, from Wikipedia): no scores, no statistics. Valuations (63 rows) and deal prices (7 rows) are far too few.

HOW IT IS CHECKED
    Month by month: for each month, the model is trained only on what came before it and tested on that month.
    The gap to the simple guess is reported with a margin of error, and only counts as a win when the whole
    margin is on the model's side. It is compared with the simplest possible guess: "next week will look like last week". If the model
    does not beat that guess, the report says so.

Every output is an ESTIMATE. The inputs are Wikimedia's public page-view counts (source link on every row).

    python model/fan_model.py train     train, test, save the model and the accuracy report
    python model/fan_model.py score     re-score with the saved model (run after every refresh)
"""

from __future__ import annotations

import json
import pickle
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = Path.home() / "rise" / "data"
MODEL_FILE, REPORT_FILE, SCORES_FILE = OUT / "fan_model.pkl", OUT / "fan_model_report.json", OUT / "fan_estimates.csv"
HORIZON = 7
FEATURES = ["log_last7", "log_last14", "log_last28", "trend_7_vs_28", "trend_1_vs_7", "spike_7", "volatility_28",
            "weekday", "is_team", "days_since_peak"]
# The game calendar. Regular-season dates are published months ahead, so "games in the next 7 days" is fair to use.
# Playoff games are only counted looking back: a week ahead, nobody knows which teams will still be playing.
SCHEDULE_FEATURES = ["games_last7", "games_next7", "playoff_last7", "days_to_next_game", "days_since_last_game"]
ALL_FEATURES = FEATURES + SCHEDULE_FEATURES
CURRENT_SEASON = 2026


def load_views() -> pd.DataFrame:
    """Daily page views, one column per team or athlete. Days with no count are left empty, never filled in."""
    f = pd.read_csv(ROOT / "data" / "fan_interest.csv")
    f = f[f["metric"] == "wikipedia_pageviews"]
    wide = f.pivot_table(index="date", columns="entity", values="value")
    wide.index = pd.to_datetime(wide.index)
    hist = OUT / "pageviews_history.csv"            # years of earlier counts, pulled once by scripts/backfill.py
    if hist.exists():
        h = pd.read_csv(hist).pivot_table(index="date", columns="entity", values="views")
        h.index = pd.to_datetime(h.index)
        wide = pd.concat([h[h.index < wide.index.min()], wide]).sort_index()
    return wide.asfreq("D")


def load_calendar() -> tuple[dict, dict]:
    """({team_id: sorted game days}, {team_id: playoff game days}) and nothing else: no scores, no statistics."""
    path = ROOT / "data" / "games.csv"
    if not path.exists():
        return {}, {}
    g = pd.read_csv(path)
    g["date"] = pd.to_datetime(g["date"])
    games = {t: np.sort(d["date"].values) for t, d in g.groupby("team_id")}
    playoffs = {t: np.sort(d["date"].values) for t, d in g[g["phase"] == "playoffs"].groupby("team_id")}
    ahead = {t: np.sort(d["date"].values) for t, d in g[g["phase"] != "playoffs"].groupby("team_id")}   # known in advance
    return {"all": games, "playoffs": playoffs, "ahead": ahead}, playoffs


def entity_teams() -> dict:
    """Which team's calendar applies to each page: a team's own, or the team an athlete plays for."""
    teams = pd.read_csv(ROOT / "data" / "teams.csv")
    ath = pd.read_csv(ROOT / "data" / "athletes.csv")
    out = dict(zip(teams["name"], teams["id"]))
    out.update({n: t for n, t in zip(ath["name"], ath["team_id"]) if isinstance(t, str)})
    return out


def schedule_at(team_id, day: pd.Timestamp, games: dict, playoffs: dict, is_team: bool = True) -> dict:
    # RISE knows which team an athlete plays for now, not where she played in earlier years (or that she was in college),
    # so an athlete only gets her team's calendar for the current season. Earlier years are left empty, never guessed.
    if not is_team and day.year < CURRENT_SEASON:
        return {k: np.nan for k in SCHEDULE_FEATURES}
    d = np.datetime64(day)
    week = np.timedelta64(7, "D")
    none = np.array([], dtype="datetime64[ns]")
    gd, pd_, fut = games["all"].get(team_id, none), games["playoffs"].get(team_id, none), games["ahead"].get(team_id, none)
    nxt, prev = fut[fut > d], gd[gd <= d]
    return {"games_last7": int(((gd > d - week) & (gd <= d)).sum()), "games_next7": int(((fut > d) & (fut <= d + week)).sum()),
            "playoff_last7": int(((pd_ > d - week) & (pd_ <= d)).sum()),
            "days_to_next_game": min(60, int((nxt[0] - d) / np.timedelta64(1, "D"))) if len(nxt) else 60,
            "days_since_last_game": min(60, int((d - prev[-1]) / np.timedelta64(1, "D"))) if len(prev) else 60}


def features_at(series: pd.Series, day: pd.Timestamp, is_team: bool):
    """What was known at the end of `day`. Returns None when the last 28 days are not complete."""
    past = series.loc[:day].tail(28)
    if len(past) < 28 or past.isna().any():
        return None
    last7, last14, last28 = past.tail(7).mean(), past.tail(14).mean(), past.mean()
    peak_pos = int(np.argmax(past.values))
    return {
        "log_last7": np.log1p(last7), "log_last14": np.log1p(last14), "log_last28": np.log1p(last28),
        "trend_7_vs_28": np.log1p(last7) - np.log1p(last28),
        "trend_1_vs_7": np.log1p(past.iloc[-1]) - np.log1p(last7),
        "spike_7": np.log1p(past.tail(7).max()) - np.log1p(last7),
        "volatility_28": float(np.log1p(past).std()),
        "weekday": day.dayofweek, "is_team": int(is_team), "days_since_peak": 27 - peak_pos,
    }


def build_rows(wide: pd.DataFrame, teams: set, with_target: bool = True) -> pd.DataFrame:
    rows = []
    games, playoffs = load_calendar()
    team_of = entity_teams()
    for entity in wide.columns:
        s = wide[entity]
        for day in s.index[27:]:
            feats = features_at(s, day, entity in teams)
            if feats is None:
                continue
            feats.update(schedule_at(team_of.get(entity), day, games, playoffs, entity in teams))
            nxt = s.loc[day + pd.Timedelta(days=1): day + pd.Timedelta(days=HORIZON)]
            if with_target:
                if len(nxt) < HORIZON or nxt.isna().any():
                    continue
                feats["target"] = np.log1p(nxt.mean()) - feats["log_last7"]      # change versus the last 7 days
            rows.append({"entity": entity, "day": day, **feats})
    return pd.DataFrame(rows)


def candidates() -> dict:
    """Both models aim at the typical (median) miss, so one viral week does not dominate the training."""
    from sklearn.ensemble import HistGradientBoostingRegressor

    out = {"scikit-learn gradient boosting": HistGradientBoostingRegressor(loss="absolute_error", max_depth=3, learning_rate=0.05,
                                                                         max_iter=200, min_samples_leaf=40, random_state=0)}
    try:
        from lightgbm import LGBMRegressor
        out["LightGBM"] = LGBMRegressor(objective="l1", n_estimators=200, learning_rate=0.05, num_leaves=8, min_child_samples=40,
                                        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=0, verbose=-1)
    except Exception:  # noqa: BLE001  (LightGBM is optional: the scikit-learn model still runs without it)
        pass
    return out


def measure(actual_change: np.ndarray, predicted_change: np.ndarray) -> dict:
    """Errors on weeks the model had not seen. `change` is log(next 7-day average) minus log(last 7-day average)."""
    err = np.abs(actual_change - predicted_change)
    moved = np.abs(actual_change) > np.log(1.10)            # weeks where interest really moved by more than 10%
    return {"typical_error_pct": round(float((np.exp(np.median(err)) - 1) * 100), 1),
            "big_miss_pct": round(float((np.exp(np.quantile(err, 0.9)) - 1) * 100), 1),       # 1 week in 10 was off by more than this
            "direction_right_pct": round(float((np.sign(predicted_change[moved]) == np.sign(actual_change[moved])).mean() * 100), 1),
            "weeks_tested": int(len(err))}


def _median_pct(err: np.ndarray) -> float:
    return float((np.exp(np.median(err)) - 1) * 100)


def margin_of_error(entities: np.ndarray, err_simple: np.ndarray, err_model: np.ndarray, rounds: int = 400) -> tuple:
    """How sure the comparison is. Whole teams and athletes are re-drawn at random (their weeks move together, so
    re-drawing single weeks would look more certain than it is). Returns the 90% range for
    (model typical miss - simple-guess typical miss), in percentage points. Negative means the model is better."""
    rng = np.random.default_rng(0)
    groups = {e: np.where(entities == e)[0] for e in np.unique(entities)}
    names = list(groups)
    diffs = []
    for _ in range(rounds):
        idx = np.concatenate([groups[n] for n in rng.choice(names, size=len(names), replace=True)])
        diffs.append(_median_pct(err_model[idx]) - _median_pct(err_simple[idx]))
    return float(np.quantile(diffs, 0.05)), float(np.quantile(diffs, 0.95))


def train(max_test_months: int = 36) -> dict:
    """Month-by-month test: for each month, train on everything before it (leaving a 7-day gap) and test on that month."""
    wide = load_views()
    teams = set(pd.read_csv(ROOT / "data" / "teams.csv")["name"])
    rows = build_rows(wide, teams)
    rows["month"] = rows["day"].dt.to_period("M")
    months = sorted(rows["month"].unique())
    # need a year of history before the first test month when we have it; otherwise start 40% of the way in
    first = 12 if len(months) >= 18 else max(1, int(len(months) * 0.4))
    test_months = months[first:][-max_test_months:]
    names = list(candidates())
    per_month, parts = [], []
    for m in test_months:
        start = m.to_timestamp()
        tr = rows[rows["day"] <= start - pd.Timedelta(days=HORIZON + 1)]
        te = rows[rows["month"] == m]
        if te.empty or len(tr) < 500:
            continue
        y = te["target"].values
        rec = {"entity": te["entity"].values, "y": y}
        line = {"month": str(m), "weeks_tested": int(len(y)), "simple_guess": round(_median_pct(np.abs(y)), 1)}
        for name, model in candidates().items():
            model.fit(tr[ALL_FEATURES], tr["target"])
            rec[name] = model.predict(te[ALL_FEATURES])
            line[name] = round(_median_pct(np.abs(y - rec[name])), 1)
        per_month.append(line)
        parts.append(rec)
    y = np.concatenate([p["y"] for p in parts])
    ents = np.concatenate([p["entity"] for p in parts])
    preds = {n: np.concatenate([p[n] for p in parts]) for n in names}
    moved = np.abs(y) > np.log(1.10)
    down_share = float((y[moved] < 0).mean())
    report = {"question": "Over the next 7 days, will this team or athlete be looked up more or less than in the last 7 days, and by how much?",
              "label": "ESTIMATE", "trained_on": date.today().isoformat(),
              "inputs": "page-view history and the game calendar (dates only)",
              "data": {"pages": int(wide.shape[1]), "first_day": str(wide.index.min().date()), "last_day": str(wide.index.max().date()),
                       "daily_counts": int(wide.notna().sum().sum()), "examples": len(rows), "test_examples": int(len(y)),
                       "test_from": str(test_months[0].to_timestamp().date()), "months_tested": len(per_month),
                       "source": "Wikimedia Analytics API (public page-view counts); Wikipedia season pages (game dates)"},
              "models": {"simple guess: same as last week": measure(y, np.zeros(len(y)))}}
    # "same as last week" names no direction, so the fair direction yardstick is "always guess the more common one"
    report["models"]["simple guess: same as last week"]["direction_right_pct"] = round(max(down_share, 1 - down_share) * 100, 1)
    for name in names:
        report["models"][name] = measure(y, preds[name])
    best = min(names, key=lambda n: report["models"][n]["typical_error_pct"])
    base, mine = report["models"]["simple guess: same as last week"], report["models"][best]
    lo, hi = margin_of_error(ents, np.abs(y), np.abs(y - preds[best]))
    months_won = sum(1 for line in per_month if line[best] < line["simple_guess"])
    report["chosen"] = best
    report["by_month"] = [{"month": line["month"], "weeks_tested": line["weeks_tested"], "simple_guess": line["simple_guess"],
                           "model": line[best]} for line in per_month]
    report["months_won"] = months_won
    report["typical_miss_gap"] = {"points": round(mine["typical_error_pct"] - base["typical_error_pct"], 1),
                                  "low": round(lo, 1), "high": round(hi, 1)}
    # A win only counts when the whole margin of error is on the model's side.
    verdict = "better" if hi < 0 else ("worse" if lo > 0 else "no real difference")
    report["verdict"] = verdict
    report["beats_simple_guess"] = {"typical_error": verdict == "better",
                                    "big_misses": bool(mine["big_miss_pct"] < base["big_miss_pct"]),
                                    "direction": bool(mine["direction_right_pct"] > base["direction_right_pct"])}
    clear = mine["typical_error_pct"] <= 0.75 * base["typical_error_pct"]
    some = mine["typical_error_pct"] <= 0.90 * base["typical_error_pct"]
    most_months = months_won >= 0.7 * len(per_month)
    report["confidence"] = ("High" if verdict == "better" and clear and most_months else
                            "Medium" if verdict == "better" and some and most_months else "Low")
    miss = np.abs(y - preds[best])
    report["range_80_log"] = float(np.quantile(miss, 0.8))          # 80% of misses on the test months were inside this
    final = candidates()[best].fit(rows[ALL_FEATURES], rows["target"])  # refit on everything for live use
    OUT.mkdir(parents=True, exist_ok=True)
    with MODEL_FILE.open("wb") as f:
        pickle.dump({"model": final, "features": ALL_FEATURES, "name": best, "range_80_log": report["range_80_log"],
                     "confidence": report["confidence"]}, f)
    REPORT_FILE.write_text(json.dumps(report, indent=2))
    return report


def score() -> pd.DataFrame:
    """One ESTIMATE per team and athlete for the 7 days after the latest day in the data."""
    with MODEL_FILE.open("rb") as f:
        saved = pickle.load(f)
    wide = load_views()
    teams = set(pd.read_csv(ROOT / "data" / "teams.csv")["name"])
    last = wide.index.max()
    games, playoffs = load_calendar()
    team_of = entity_teams()
    out = []
    for entity in wide.columns:
        feats = features_at(wide[entity], last, entity in teams)
        if feats is None:
            continue                                   # not enough recent days: no estimate rather than a guess
        feats.update(schedule_at(team_of.get(entity), last, games, playoffs, entity in teams))
        change = float(saved["model"].predict(pd.DataFrame([feats])[saved["features"]])[0])
        last7 = float(np.expm1(feats["log_last7"]))
        r = saved["range_80_log"]
        out.append({"entity": entity, "kind": "team" if entity in teams else "athlete", "data_through": str(last.date()),
                    "last_7_day_avg": round(last7), "estimate_next_7_day_avg": round(float(np.expm1(feats["log_last7"] + change))),
                    "estimate_low": round(float(np.expm1(feats["log_last7"] + change - r))),
                    "estimate_high": round(float(np.expm1(feats["log_last7"] + change + r))),
                    "estimate_change_pct": round((np.exp(change) - 1) * 100, 1),
                    "label": "ESTIMATE", "confidence": saved.get("confidence", "Low"), "model": saved["name"], "scored_on": date.today().isoformat(),
                    "source_url": "https://wikimedia.org/api/rest_v1/metrics/pageviews/",
                    "note": "Model estimate from public Wikipedia page-view counts. Not a fact and not advice."})
    df = pd.DataFrame(out).sort_values("estimate_change_pct", ascending=False)
    df.to_csv(SCORES_FILE, index=False)
    return df


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "score"
    if cmd == "train":
        rep = train()
        print(json.dumps(rep, indent=2))
    df = score()
    print(f"\n{len(df)} ESTIMATES written to {SCORES_FILE}")
