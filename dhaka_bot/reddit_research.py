"""Reddit search for market analysis.

Reddit is read when a question is about a traded market: a price, earnings, or
a named commodity, index, or ticker. The posts are community discussion, not a
resolution source. www.reddit.com blocks many server searches. The workaround
is another search of the same market words in the Arctic Shift public archive.
A bot check is left alone.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

import requests

logger = logging.getLogger(__name__)

USER_AGENT = "metaculus-dhaka-bot/0.1 (forecast research)"
_STOPWORDS = {
    "the",
    "a",
    "an",
    "of",
    "to",
    "and",
    "or",
    "will",
    "be",
    "in",
    "on",
    "for",
    "by",
    "at",
    "is",
    "are",
    "what",
    "when",
    "how",
    "many",
    "from",
    "with",
    "that",
    "this",
    "than",
    "into",
    "over",
    "under",
    "about",
    "after",
    "before",
    "between",
    "does",
    "did",
    "has",
    "have",
    "its",
    "their",
    "do",
    "through",
    "next",
}

# Medium-sized communities. The largest subreddits time out on archive keyword search.
_KEYWORD_SUBS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("bangladesh", "dhaka"), ("bangladesh", "Dhaka")),
    (("crude oil", "brent", "wti"), ("oil", "energy")),
    (("gold", "silver"), ("Gold", "Silverbugs")),
    (("s&p", "nasdaq", "earnings"), ("stocks", "investing")),
    (("inflation", "cpi", "unemployment", "gdp", "recession", "fed funds"), ("economics", "AskEconomics")),
    (("election", "parliament", "president"), ("politics", "geopolitics")),
    (("openai", "anthropic", "gemini", "artificial intelligence"), ("singularity", "artificial")),
    (("climate", "emissions", "hurricane"), ("climate", "climatechange")),
    (("ukraine", "gaza", "taiwan"), ("geopolitics", "CredibleDefense")),
)

_SUBREDDIT_RE = re.compile(r"\br/([A-Za-z0-9_]{2,21})\b")
_CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,5})\b")
# Traded markets only. A bare "price" or "oil" is not enough.
_MARKET_TERMS = (
    "gold",
    "silver",
    "crude oil",
    "crude",
    "brent",
    "wti",
    "nasdaq",
    "s&p",
    "sp500",
    "s&p500",
    "dow jones",
    "earnings",
    "stock",
    "stocks",
    "share price",
    "commodity",
    "commodities",
    "market cap",
    "ticker",
    "ipo",
)


def is_market_analysis(question_text: str) -> bool:
    """True when Reddit should supply community market discussion."""
    text = question_text or ""
    if _CASHTAG_RE.search(text):
        return True
    lowered = text.lower()
    return any(term in lowered for term in _MARKET_TERMS)


def search_query(question_text: str) -> str:
    words = re.findall(r"[A-Za-z0-9$&'.+-]+", question_text)
    kept = [word for word in words if word.lower() not in _STOPWORDS]
    query = " ".join(kept[:12]).strip()
    return query[:180] or question_text[:180]


def subreddits_for(question_text: str) -> list[str]:
    """Explicit r/ names win. Otherwise the first matching topic, at most two."""
    explicit = _SUBREDDIT_RE.findall(question_text)
    if explicit:
        seen: list[str] = []
        for name in explicit:
            if name not in seen:
                seen.append(name)
        return seen[:2]
    lowered = question_text.lower()
    for keys, subs in _KEYWORD_SUBS:
        if any(key in lowered for key in keys):
            return list(subs[:2])
    if is_market_analysis(question_text):
        return ["stocks", "investing"]
    return []


def parse_reddit_listing(payload: dict[str, Any]) -> list[dict[str, Any]]:
    children = (payload.get("data") or {}).get("children") or []
    posts: list[dict[str, Any]] = []
    for child in children:
        data = child.get("data") or {}
        title = (data.get("title") or "").strip()
        if not title:
            continue
        permalink = data.get("permalink") or ""
        if permalink and permalink.startswith("/"):
            permalink = "https://www.reddit.com" + permalink
        posts.append(
            {
                "title": title,
                "text": (data.get("selftext") or "").strip(),
                "subreddit": data.get("subreddit") or "",
                "score": data.get("score"),
                "created_utc": data.get("created_utc"),
                "url": permalink or data.get("url") or "",
            }
        )
    return posts


def parse_arctic_posts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    for row in payload.get("data") or []:
        title = (row.get("title") or "").strip()
        subreddit = row.get("subreddit") or ""
        post_id = row.get("id") or ""
        if not title or not subreddit or not post_id:
            continue
        posts.append(
            {
                "title": title,
                "text": (row.get("selftext") or "").strip(),
                "subreddit": subreddit,
                "score": row.get("score"),
                "created_utc": row.get("created_utc"),
                "url": f"https://www.reddit.com/r/{subreddit}/comments/{post_id}",
            }
        )
    return posts


def format_posts(posts: list[dict[str, Any]], *, source: str) -> str:
    if not posts:
        return ""
    lines = [
        f"Reddit search via {source}. These are unvetted community posts, not resolution sources.",
    ]
    for post in posts[:6]:
        created = _format_time(post.get("created_utc"))
        score = post.get("score")
        score_bit = f" score={score}" if score is not None else ""
        text = re.sub(r"\s+", " ", post.get("text") or "")[:360]
        lines.append(
            f"- r/{post.get('subreddit')} {created}{score_bit}: {post['title']}"
            + (f" — {text}" if text else "")
            + (f" ({post['url']})" if post.get("url") else "")
        )
    return "\n".join(lines)


def _format_time(created_utc: Any) -> str:
    try:
        stamp = float(created_utc)
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")


def fetch_reddit_official(query: str, *, session: requests.Session | None = None) -> list[dict[str, Any]]:
    http = session or requests
    response = http.get(
        "https://www.reddit.com/search.json",
        params={"q": query, "sort": "relevance", "t": "year", "limit": 5, "type": "link"},
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=12,
    )
    response.raise_for_status()
    return parse_reddit_listing(response.json())


def _archive_query(query: str) -> str:
    words = [
        word
        for word in query.split()
        if word.lower() not in _STOPWORDS and len(word) > 2
    ]
    return " ".join(words[:3]) or query[:80]


def fetch_reddit_arctic(
    query: str,
    subreddit: str,
    *,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """Title search first. Full-text search on busy subreddits often times out."""
    http = session or requests
    short = _archive_query(query)
    attempts: tuple[dict[str, str], ...] = (
        {"title": short, "after": "180d"},
        {"title": short, "after": "30d"},
        {"query": short},
    )
    fields = "title,selftext,id,created_utc,score,subreddit"
    last_error: Exception | None = None
    for extra in attempts:
        try:
            response = http.get(
                "https://arctic-shift.photon-reddit.com/api/posts/search",
                params={
                    "subreddit": subreddit,
                    "limit": 3,
                    "sort": "desc",
                    "fields": fields,
                    **extra,
                },
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=25,
            )
        except requests.RequestException as exc:
            last_error = exc
            continue
        if response.status_code == 422:
            last_error = requests.HTTPError(response.text[:200])
            continue
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            last_error = exc
            continue
        posts = parse_arctic_posts(response.json())
        if posts:
            return posts
    if last_error is not None:
        raise last_error
    return []


def search_reddit(question_text: str, *, session: requests.Session | None = None) -> str:
    """Official Reddit search, then an archive search of the same market words."""
    query = search_query(question_text)
    try:
        posts = fetch_reddit_official(query, session=session)
        if posts:
            return format_posts(posts, source="reddit.com search")
    except requests.RequestException as exc:
        logger.info("Reddit search.json unavailable (%s); trying the archive", exc)

    collected: list[dict[str, Any]] = []
    for subreddit in subreddits_for(question_text):
        try:
            collected.extend(fetch_reddit_arctic(query, subreddit, session=session))
        except requests.RequestException as exc:
            logger.info("Arctic Shift r/%s failed: %s", subreddit, exc)
        if len(collected) >= 3:
            break
    tokens = [word.lower() for word in query.split() if len(word) > 3]
    matched = [
        post
        for post in collected
        if any(token in post["title"].lower() for token in tokens)
    ]
    return format_posts(matched or collected, source="Arctic Shift archive")
