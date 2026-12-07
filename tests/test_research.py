"""Offline research routing. Feed functions are patched, so nothing is fetched."""

import asyncio
from datetime import datetime, timedelta, timezone

import dhaka_bot.research as research
from dhaka_bot.reddit_research import (
    parse_arctic_posts,
    parse_reddit_listing,
    search_query,
    subreddits_for,
)
from dhaka_bot.research import (
    archive_allowed,
    close_gate_active,
    gather_research,
    market_symbols,
    relevant,
    resolution_urls,
)


class NumericStub:
    def __init__(self, text, close_time=None, criteria=""):
        self.question_text = text
        self.resolution_criteria = criteria
        self.fine_print = ""
        self.background_info = ""
        self.close_time = close_time
        self.page_url = "https://www.metaculus.com/questions/1"


class BinaryStub(NumericStub):
    pass


def _patch_feeds(monkeypatch, calls, *, yahoo="GC=F: 2650 USD", markets="Polymarket: Will the Bangladesh election happen prices=['0.4','0.6']"):
    async def ask(query, *, allow_archive):
        calls["archive"] = allow_archive
        calls["ask"] = query
        return "AskNews latest (1 call):\n- a headline"

    def pages(text, **kwargs):
        calls["pages"] = text
        return ""

    def fred(query, api_key, **kwargs):
        calls["fred"] = query
        return "FRED UNRATE: 2026-01-01=4.2"

    def yahoo_fn(symbols, **kwargs):
        calls["yahoo"] = symbols
        return yahoo

    def poly(query, **kwargs):
        calls["poly"] = query
        return markets

    def mani(query, **kwargs):
        calls["mani"] = query
        return ""

    def reddit(text, **kwargs):
        calls["reddit"] = text
        return "Reddit search via test.\n- r/test 2026-12-01: a community post"

    monkeypatch.setattr(research, "fetch_asknews", ask)
    monkeypatch.setattr(research, "fetch_resolution_pages", pages)
    monkeypatch.setattr(research, "fetch_fred", fred)
    monkeypatch.setattr(research, "fetch_yahoo", yahoo_fn)
    monkeypatch.setattr(research, "fetch_polymarket", poly)
    monkeypatch.setattr(research, "fetch_manifold", mani)
    monkeypatch.setattr(research, "search_reddit", reddit)


def test_archive_and_close_gate_helpers():
    assert archive_allowed(tier_allows=True, mode="tournament") is True
    assert archive_allowed(tier_allows=True, mode="minibench") is False
    assert archive_allowed(tier_allows=True, mode="test_questions") is False
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert close_gate_active(now + timedelta(minutes=10), now, 30)
    assert not close_gate_active(now + timedelta(hours=5), now, 30)
    assert market_symbols("Gold versus the S&P 500, plus $AAPL") == ["AAPL", "GC=F", "^GSPC"]
    assert resolution_urls("See https://example.com/rules and https://www.metaculus.com/questions/1") == [
        "https://example.com/rules"
    ]
    assert not resolution_urls("http://127.0.0.1/secret")
    assert relevant("Bangladesh election turnout", "Will the Bangladesh election happen")
    assert not relevant("Bangladesh election turnout", "Will gold close above 3000")


def test_reddit_only_when_planned_feeds_do_not_cover(monkeypatch):
    calls = {}
    _patch_feeds(monkeypatch, calls)
    text = "How many seats will the opposition win on the city council?"
    report = asyncio.run(gather_research(NumericStub(text), allow_archive=True))
    assert "reddit" in calls
    assert "Reddit search" in report
    assert "yahoo" not in calls
    assert calls["archive"] is True

    calls.clear()
    asyncio.run(
        gather_research(NumericStub("What will the gold price be at year end?"), allow_archive=False)
    )
    assert "yahoo" in calls
    assert "reddit" not in calls

    calls.clear()
    _patch_feeds(monkeypatch, calls, yahoo="")
    asyncio.run(gather_research(NumericStub("What will the gold price be at year end?"), allow_archive=False))
    assert "reddit" in calls

    calls.clear()
    asyncio.run(
        gather_research(
            BinaryStub("Will the Bangladesh election happen before 2027?"),
            allow_archive=True,
        )
    )
    assert "poly" in calls
    assert "reddit" not in calls

    calls.clear()
    _patch_feeds(monkeypatch, calls, markets="")
    asyncio.run(
        gather_research(
            BinaryStub("Will the Bangladesh election happen before 2027?"),
            allow_archive=True,
        )
    )
    assert "reddit" in calls


def test_close_gate_skips_reddit_and_archive(monkeypatch):
    calls = {}
    _patch_feeds(monkeypatch, calls)
    soon = datetime.now(timezone.utc) + timedelta(minutes=10)
    report = asyncio.run(
        gather_research(
            NumericStub("How many seats will the opposition win?", close_time=soon),
            allow_archive=True,
            close_gate_minutes=30,
        )
    )
    assert calls["archive"] is False
    assert "reddit" not in calls
    assert "Close-time gate" in report


def test_arctic_retries_after_timeout():
    from dhaka_bot.reddit_research import fetch_reddit_arctic

    class Response:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.text = "Timeout. Maybe slow down a bit"

        def raise_for_status(self):
            if self.status_code >= 400:
                import requests

                raise requests.HTTPError(self.text)

        def json(self):
            return self._payload

    class Session:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls.append(params)
            if len(self.calls) == 1:
                return Response(422, {"data": None})
            return Response(
                200,
                {
                    "data": [
                        {
                            "title": "Gold price thread",
                            "selftext": "still climbing",
                            "id": "abc",
                            "subreddit": "Gold",
                            "created_utc": 1796601600,
                            "score": 4,
                        }
                    ]
                },
            )

    session = Session()
    posts = fetch_reddit_arctic("gold price through 2026", "Gold", session=session)
    assert posts[0]["title"] == "Gold price thread"
    assert session.calls[0]["title"] == "gold price 2026"
    assert "after" not in session.calls[1] or session.calls[1].get("title")


def test_reddit_parsers_and_subreddit_choice():
    listing = {
        "data": {
            "children": [
                {
                    "data": {
                        "title": "Council vote thread",
                        "selftext": "counting continues",
                        "subreddit": "bangladesh",
                        "score": 12,
                        "created_utc": 1796601600,
                        "permalink": "/r/bangladesh/comments/abc/council",
                    }
                }
            ]
        }
    }
    posts = parse_reddit_listing(listing)
    assert posts[0]["url"] == "https://www.reddit.com/r/bangladesh/comments/abc/council"
    arctic = parse_arctic_posts(
        {"data": [{"title": "Gold thread", "selftext": "", "id": "xyz", "subreddit": "Gold", "created_utc": 1796601600, "score": 3}]}
    )
    assert arctic[0]["url"].endswith("/r/Gold/comments/xyz")
    assert subreddits_for("see r/Dhaka for the count") == ["Dhaka"]
    assert subreddits_for("What will gold do next") == ["Gold", "Silverbugs"]
    assert "seats" in search_query("How many seats will the opposition win?")
