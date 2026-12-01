import csv

from rise.news import build_matcher, categorize, fetch_news, parse_feed
from rise.tables import TABLES

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Chicago Sky sign jersey patch sponsor</title><link>https://ex.org/a</link><pubDate>Mon, 23 Nov 2026 10:00:00 GMT</pubDate><description>SECRET BODY</description></item>
<item><title>NFL week 12 picks</title><link>https://ex.org/b</link></item>
<item><title>Caitlin Clark named to team; call 312-555-1234567</title><link>https://ex.org/c</link></item>
</channel></rss>"""


class FakeResp:
    content = RSS
    def raise_for_status(self): pass


class FakeSession:
    headers = {}
    def get(self, url, timeout=0): return FakeResp()


def test_parse_ignores_descriptions():
    items = parse_feed(RSS)
    assert len(items) == 3 and items[0]["date"] == "2026-11-23" and "SECRET" not in str(items)


def test_categorize_whole_words():
    assert categorize("WNBA stakeouts at the hotel") == "other"
    assert categorize("Owner sells stake in team") == "ownership"
    assert categorize("Sky sign jersey patch sponsor") == "deal"


def test_fetch_keeps_relevant_only_and_dedupes(tmp_path):
    feeds = tmp_path / "feeds.csv"
    feeds.write_text("name,url,scope,enabled,note\nTest,https://ex.org/feed,general,yes,\nOff,https://ex.org/off,general,optional,\n")
    news = tmp_path / "news.csv"
    with news.open("w", newline="") as f:
        csv.writer(f).writerow(TABLES["news_items"].all_columns)
    rep = fetch_news(["Chicago Sky"], ["Caitlin Clark"], feeds_path=feeds, news_path=news, session=FakeSession())
    rows = list(csv.DictReader(news.open()))
    # NFL item dropped (not relevant); Clark item dropped by the no-phone-number rule; optional feed skipped
    assert rep.added == 1 and len(rep.per_feed) == 1 and rows[0]["entity"] == "Chicago Sky" and rows[0]["category"] == "deal"
    assert rows[0]["summary"] == "" and rows[0]["label"] == "Reported" and rows[0]["source_url"] == "https://ex.org/a"
    assert fetch_news(["Chicago Sky"], [], feeds_path=feeds, news_path=news, session=FakeSession()).added == 0


def test_matcher():
    rel, ent = build_matcher(["Chicago Sky"], ["Angel Reese"])
    assert rel("Angel Reese signs deal") and not rel("Skyline views in Chicago")
    assert ent("Angel Reese signs deal") == ("athlete", "Angel Reese") and ent("WNBA news") == ("league", "WNBA")


def test_stale_and_mark(tmp_path):
    from rise.news import is_stale, mark_fetched
    f = tmp_path / "last.txt"
    assert is_stale(3, f)
    mark_fetched(f)
    assert not is_stale(3, f) and is_stale(0, f)
