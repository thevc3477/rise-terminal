"""Fan interest model: one question, answered honestly.

QUESTION
    Over the next 7 days, how many times a day will people look up this team or athlete on Wikipedia,
    compared with the last 7 days?

WHY THIS QUESTION
    It is the only thing in RISE with enough history to test a prediction: about 10,000 daily counts for 57
    teams and athletes. The model also sees the game calendar (dates only, from Wikipedia): no scores, no statistics. Valuations (63 rows) and deal prices (7 rows) are far too few.

HOW IT IS CHECKED
    The model is trained on the earlier part of the history and tested on the following two weeks, which it has
    never seen; then the window moves forward and the test repeats. It is compared with the simplest possible guess: "next week will look like last week". If the model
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


def load_views() -> pd.DataFrame:
    """Daily page views, one column per team or athlete. Days with no count are left empty, never filled in."""
    f = pd.read_csv(ROOT / "data" / "fan_interest.csv")
    f = f[f["metric"] == "wikipedia_pageviews"]
    wide = f.pivot_table(index="date", columns="entity", values="value")
    wide.index = pd.to_datetime(wide.index)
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


def schedule_at(team_id, day: pd.Timestamp, games: dict, playoffs: dict) -> dict:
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
            feats.update(schedule_at(team_of.get(entity), day, games, playoffs))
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


def train() -> dict:
    wide = load_views()
    teams = set(pd.read_csv(ROOT / "data" / "teams.csv")["name"])
    rows = build_rows(wide, teams)
    days = sorted(rows["day"].unique())
    # Walk forward: train on everything up to a date, test on the following 14 days, move on, repeat.
    # A 7-day gap is left before each test block so no training answer overlaps a test week.
    preds: dict = {}
    actual = []
    first_test = None
    for start in range(int(len(days) * 0.4), len(days) - 7, 14):
        cut, end = days[start], days[min(start + 14, len(days) - 1)]
        tr = rows[rows["day"] <= cut - pd.Timedelta(days=HORIZON)]
        te = rows[(rows["day"] > cut) & (rows["day"] <= end)]
        if te.empty or len(tr) < 500:
            continue
        first_test = first_test or te["day"].min()
        actual.append(te["target"].values)
        for name, model in candidates().items():
            model.fit(tr[ALL_FEATURES], tr["target"])
            preds.setdefault(name, []).append(model.predict(te[ALL_FEATURES]))
    y = np.concatenate(actual)
    down_share = float((y[np.abs(y) > np.log(1.10)] < 0).mean())
    report = {"question": "Over the next 7 days, will this team or athlete be looked up more or less than in the last 7 days, and by how much?",
              "label": "ESTIMATE", "trained_on": date.today().isoformat(),
              "data": {"pages": int(wide.shape[1]), "first_day": str(wide.index.min().date()), "last_day": str(wide.index.max().date()),
                       "daily_counts": int(wide.notna().sum().sum()), "examples": len(rows), "test_examples": int(len(y)),
                       "test_from": str(pd.Timestamp(first_test).date()),
                       "source": "Wikimedia Analytics API (public page-view counts)"},
              "models": {"simple guess: same as last week": measure(y, np.zeros(len(y)))}}
    # "same as last week" names no direction, so the fair direction yardstick is "always guess the more common one"
    report["models"]["simple guess: same as last week"]["direction_right_pct"] = round(max(down_share, 1 - down_share) * 100, 1)
    for name, p in preds.items():
        report["models"][name] = measure(y, np.concatenate(p))
    best = min(preds, key=lambda n: report["models"][n]["typical_error_pct"])
    base, mine = report["models"]["simple guess: same as last week"], report["models"][best]
    report["chosen"] = best
    report["beats_simple_guess"] = {"typical_error": bool(mine["typical_error_pct"] < base["typical_error_pct"]),
                                    "big_misses": bool(mine["big_miss_pct"] < base["big_miss_pct"]),
                                    "direction": bool(mine["direction_right_pct"] > base["direction_right_pct"])}
    wins = sum(report["beats_simple_guess"].values())
    # High needs a clear margin, not just a win: the typical miss must be at least a quarter smaller than the simple guess
    clear = mine["typical_error_pct"] <= 0.75 * base["typical_error_pct"]
    some = mine["typical_error_pct"] <= 0.90 * base["typical_error_pct"]      # Medium needs at least a 10% smaller typical miss
    report["confidence"] = "High" if (wins == 3 and clear) else ("Medium" if (wins >= 2 and some) else "Low")
    report["inputs"] = "page-view history and the game calendar (dates only)"
    miss = np.abs(y - np.concatenate(preds[best]))
    report["range_80_log"] = float(np.quantile(miss, 0.8))          # 80% of misses on the test weeks were inside this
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
        feats.update(schedule_at(team_of.get(entity), last, games, playoffs))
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
