"""Parallel research: planned free feeds, then Reddit for what they do not cover.

Planned (playbook): AskNews latest-only on MiniBench and tests, latest plus
archive on FutureEval and Market Pulse; FRED; market prices; read-only
Polymarket and Manifold snapshots; the page cited in the resolution criteria.

A close-time gate drops the slower optional calls and keeps latest-only AskNews
plus the resolution page. It never invents a 0.50 forecast.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
from collections.abc import Awaitable
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urlparse

import requests

from dhaka_bot.prompts import resolution_rules
from dhaka_bot.reddit_research import search_reddit

logger = logging.getLogger(__name__)

USER_AGENT = "metaculus-dhaka-bot/0.1 (forecast research)"
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
_CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,5})\b")
_MACRO_KEYS = (
    "gdp",
    "inflation",
    "cpi",
    "unemployment",
    "payroll",
    "fed funds",
    "interest rate",
    "recession",
    "nonfarm",
    "pce",
    "treasury yield",
)
_MARKET_NAMES = (
    (("crude oil", "brent"), "BZ=F"),
    (("wti", "crude"), "CL=F"),
    (("gold",), "GC=F"),
    (("silver",), "SI=F"),
    (("s&p 500", "s&p500", "sp500"), "^GSPC"),
    (("nasdaq",), "^IXIC"),
)
_TOKEN_RE = re.compile(r"[a-z0-9]{4,}")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def question_kind(question: Any) -> str:
    name = type(question).__name__.lower()
    if "binary" in name:
        return "binary"
    if "multiple" in name:
        return "mc"
    if "date" in name:
        return "date"
    if "numeric" in name or "discrete" in name:
        return "numeric"
    return "other"


def close_gate_active(close_time: datetime | None, now: datetime, minutes: int) -> bool:
    if close_time is None or minutes <= 0:
        return False
    if close_time.tzinfo is None:
        close_time = close_time.replace(tzinfo=timezone.utc)
    remaining = close_time - now
    return timedelta(0) < remaining <= timedelta(minutes=minutes)


def market_symbols(text: str) -> list[str]:
    symbols = [tag.upper() for tag in _CASHTAG_RE.findall(text)]
    lowered = text.lower()
    for names, symbol in _MARKET_NAMES:
        if any(name in lowered for name in names):
            symbols.append(symbol)
    seen: list[str] = []
    for symbol in symbols:
        if symbol not in seen:
            seen.append(symbol)
    return seen[:3]


def looks_macro(text: str) -> bool:
    lowered = text.lower()
    return any(key in lowered for key in _MACRO_KEYS)


def relevant(query: str, candidate: str) -> bool:
    """Require shared content words so a fuzzy market hit does not crowd out Reddit."""
    query_tokens = set(_TOKEN_RE.findall(query.lower()))
    if not query_tokens:
        return False
    hits = sum(1 for token in query_tokens if token in candidate.lower())
    needed = 1 if len(query_tokens) == 1 else 2
    return hits >= needed


def resolution_urls(text: str) -> list[str]:
    found: list[str] = []
    for raw in _URL_RE.findall(text or ""):
        url = raw.rstrip(".,;")
        if not _public_http_url(url):
            continue
        host = (urlparse(url).hostname or "").lower()
        if host.endswith("metaculus.com"):
            continue
        if url not in found:
            found.append(url)
    return found[:2]


def _public_http_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def _html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def fetch_resolution_pages(text: str, *, session: requests.Session | None = None) -> str:
    http = session or requests
    chunks: list[str] = []
    for url in resolution_urls(text):
        try:
            with http.get(
                url,
                timeout=8,
                headers={"User-Agent": USER_AGENT},
                stream=True,
            ) as response:
                response.raise_for_status()
                content_type = (response.headers.get("content-type") or "").lower()
                if content_type and "html" not in content_type and "text" not in content_type:
                    continue
                raw = b""
                for block in response.iter_content(chunk_size=1024):
                    raw += block
                    if len(raw) >= 12000:
                        break
            page = _html_to_text(raw[:12000].decode("utf-8", "replace"))[:1500]
            if page:
                chunks.append(f"Resolution source {url}:\n{page}")
        except requests.RequestException as exc:
            logger.info("Resolution URL %s failed: %s", url, exc)
    return "\n\n".join(chunks)


def fetch_fred(query: str, api_key: str, *, session: requests.Session | None = None) -> str:
    http = session or requests
    search = http.get(
        "https://api.stlouisfed.org/fred/series/search",
        params={"search_text": query[:80], "api_key": api_key, "file_type": "json", "limit": 3},
        timeout=12,
    )
    search.raise_for_status()
    lines: list[str] = []
    for series in (search.json().get("seriess") or [])[:2]:
        title = series.get("title") or ""
        series_id = series.get("id") or ""
        if not series_id or not relevant(query, f"{title} {series_id}"):
            continue
        obs = http.get(
            "https://api.stlouisfed.org/fred/series/observations",
            params={
                "series_id": series_id,
                "api_key": api_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": 3,
            },
            timeout=12,
        )
        obs.raise_for_status()
        points = [
            f"{row.get('date')}={row.get('value')}"
            for row in (obs.json().get("observations") or [])
            if row.get("value") not in {None, "."}
        ]
        if points:
            lines.append(f"FRED {series_id} ({title}): " + ", ".join(points))
    return "\n".join(lines)


def fetch_yahoo(symbols: list[str], *, session: requests.Session | None = None) -> str:
    http = session or requests
    lines: list[str] = []
    for symbol in symbols[:3]:
        response = http.get(
            "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(symbol, safe=""),
            params={"range": "6mo", "interval": "1d"},
            headers={"User-Agent": USER_AGENT},
            timeout=12,
        )
        response.raise_for_status()
        result = ((response.json().get("chart") or {}).get("result") or [None])[0] or {}
        meta = result.get("meta") or {}
        price = meta.get("regularMarketPrice")
        if price is None:
            continue
        lines.append(
            f"{symbol}: {price} {meta.get('currency') or ''} ({meta.get('instrumentType') or 'price'})"
        )
    return "\n".join(lines)


def fetch_polymarket(query: str, *, session: requests.Session | None = None) -> str:
    http = session or requests
    response = http.get(
        "https://gamma-api.polymarket.com/public-search",
        params={"q": query[:120], "limit_per_type": 2},
        headers={"User-Agent": USER_AGENT},
        timeout=12,
    )
    response.raise_for_status()
    lines: list[str] = []
    for event in (response.json().get("events") or [])[:2]:
        for market in (event.get("markets") or [])[:4]:
            question = market.get("question") or ""
            if not relevant(query, question):
                continue
            lines.append(
                f"Polymarket: {question} outcomes={market.get('outcomes')} "
                f"prices={market.get('outcomePrices')}"
            )
    return "\n".join(lines[:4])


def fetch_manifold(query: str, *, session: requests.Session | None = None) -> str:
    http = session or requests
    response = http.get(
        "https://api.manifold.markets/v0/search-markets",
        params={"term": query[:120], "limit": 3},
        headers={"User-Agent": USER_AGENT},
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    markets = payload if isinstance(payload, list) else []
    lines: list[str] = []
    for market in markets[:3]:
        question = market.get("question") or ""
        if not relevant(query, question):
            continue
        lines.append(
            f"Manifold: {question} p={market.get('probability')} {market.get('url') or ''}"
        )
    return "\n".join(lines)


def _format_articles(articles: list[Any]) -> str:
    if not articles:
        return "(none)"
    lines: list[str] = []
    for article in articles:
        title = getattr(article, "eng_title", None) or getattr(article, "title", "") or ""
        summary = (getattr(article, "summary", None) or "")[:400]
        url = getattr(article, "article_url", "") or ""
        published = getattr(article, "pub_date", "")
        lines.append(f"- {title} ({published}) {url}\n  {summary}")
    return "\n".join(lines)


async def _safe_asknews(query: str, *, allow_archive: bool) -> str:
    try:
        return await fetch_asknews(query, allow_archive=allow_archive)
    except Exception as exc:  # noqa: BLE001 — an empty research note beats a dropped question
        logger.warning("AskNews failed: %s", exc)
        return ""


async def fetch_asknews(query: str, *, allow_archive: bool) -> str:
    client_id = os.getenv("ASKNEWS_CLIENT_ID")
    secret = os.getenv("ASKNEWS_SECRET")
    api_key = os.getenv("ASKNEWS_API_KEY")
    placeholder = {"", "REPLACE_ME"}
    has_oauth = bool(client_id and secret and client_id not in placeholder and secret not in placeholder)
    has_key = bool(api_key and api_key not in placeholder)
    if not has_oauth and not has_key:
        return ""
    from asknews_sdk import AsyncAskNewsSDK

    async with AsyncAskNewsSDK(
        client_id=client_id if has_oauth else None,
        client_secret=secret if has_oauth else None,
        api_key=None if has_oauth else api_key,
        scopes={"news"},
    ) as ask:
        latest = await ask.news.search_news(
            query=query,
            n_articles=6,
            return_type="both",
            strategy="latest news",
        )
        chunks = ["AskNews latest (1 call):\n" + _format_articles(latest.as_dicts)]
        if allow_archive:
            # Free-tier spacing. Archive search is the 5-call product.
            await asyncio.sleep(11)
            archive = await ask.news.search_news(
                query=query,
                n_articles=8,
                return_type="both",
                strategy="news knowledge",
            )
            chunks.append(
                "AskNews archive (5 calls; FutureEval and Market Pulse only):\n"
                + _format_articles(archive.as_dicts)
            )
    return "\n\n".join(chunks)


def archive_allowed(*, tier_allows: bool, mode: str) -> bool:
    """MiniBench and the testing area stay on the 1-call latest search."""
    if mode in {"minibench", "test_questions"}:
        return False
    return tier_allows


def _planned_specialists(question: Any) -> list[str]:
    text = getattr(question, "question_text", "") or ""
    kind = question_kind(question)
    planned: list[str] = []
    fred_key = os.getenv("FRED_API_KEY") or ""
    if kind in {"numeric", "date"} and looks_macro(text) and fred_key not in {"", "REPLACE_ME"}:
        planned.append("fred")
    if market_symbols(text):
        planned.append("yahoo")
    if kind in {"binary", "mc"}:
        planned.extend(["polymarket", "manifold"])
    return planned


async def _run_specialists(question: Any, names: list[str]) -> str:
    text = getattr(question, "question_text", "") or ""
    tasks: list[Awaitable[str]] = []
    if "fred" in names:
        tasks.append(asyncio.to_thread(fetch_fred, text, os.environ["FRED_API_KEY"]))
    if "yahoo" in names:
        tasks.append(asyncio.to_thread(fetch_yahoo, market_symbols(text)))
    if "polymarket" in names:
        tasks.append(asyncio.to_thread(fetch_polymarket, text))
    if "manifold" in names:
        tasks.append(asyncio.to_thread(fetch_manifold, text))
    if not tasks:
        return ""
    results = await asyncio.gather(*tasks, return_exceptions=True)
    chunks: list[str] = []
    for result in results:
        if isinstance(result, Exception):
            logger.info("Planned feed failed: %s", result)
            continue
        if result.strip():
            chunks.append(result.strip())
    return "\n\n".join(chunks)


async def gather_research(
    question: Any,
    *,
    allow_archive: bool,
    now: datetime | None = None,
    close_gate_minutes: int = 30,
) -> str:
    now = now or datetime.now(timezone.utc)
    text = getattr(question, "question_text", "") or ""
    criteria = "\n".join(
        part
        for part in (
            getattr(question, "resolution_criteria", None) or "",
            getattr(question, "fine_print", None) or "",
        )
        if part
    )
    tight = close_gate_active(getattr(question, "close_time", None), now, close_gate_minutes)
    use_archive = allow_archive and not tight
    specialists = [] if tight else _planned_specialists(question)

    ask_task = asyncio.create_task(_safe_asknews(text[:400], allow_archive=use_archive))
    page_task = asyncio.create_task(asyncio.to_thread(fetch_resolution_pages, criteria))
    specialist_task = (
        asyncio.create_task(_run_specialists(question, specialists)) if specialists else None
    )

    ask_text, page_text = await asyncio.gather(ask_task, page_task)
    specialist_text = ""
    if specialist_task is not None:
        specialist_text = await specialist_task

    reddit_text = ""
    reddit_reason = ""
    if not tight and os.getenv("REDDIT_RESEARCH", "1").strip().lower() not in {"0", "false", "no"}:
        # Reddit covers research the playbook's feed list does not: no matching
        # specialist, or the specialist calls came back empty.
        if not specialists:
            reddit_reason = (
                "outside the planned feeds (AskNews still runs; no FRED series, "
                "market price, or prediction-market prior applies)"
            )
        elif not specialist_text.strip():
            reddit_reason = "the planned FRED, price, or prediction-market feeds returned nothing"
        if reddit_reason:
            try:
                reddit_text = await asyncio.to_thread(search_reddit, text)
            except Exception as exc:  # noqa: BLE001 — research must not sink the forecast
                logger.info("Reddit search failed: %s", exc)

    sections = [
        resolution_rules(now.strftime("%Y-%m-%d %H:%M UTC")),
        "Resolution criteria (assume unresolved unless clearly already decided):",
        getattr(question, "resolution_criteria", None) or "(none)",
        "Fine print:",
        getattr(question, "fine_print", None) or "(none)",
    ]
    if tight:
        sections.append(
            f"Close-time gate: under {close_gate_minutes} minutes to close, "
            "so archive search, FRED, prices, markets, and Reddit were skipped."
        )
    if page_text:
        sections.append(page_text)
    sections.append(ask_text or "AskNews: (not configured or empty)")
    if specialist_text:
        sections.append(specialist_text)
    if reddit_text:
        sections.append(f"Reddit search ({reddit_reason}):\n{reddit_text}")
    elif reddit_reason:
        sections.append(f"Reddit search ({reddit_reason}): (no posts retrieved)")
    combined = "\n\n".join(section for section in sections if section)
    logger.info(
        "Research for %s (%d chars, archive=%s, reddit=%s)",
        getattr(question, "page_url", None),
        len(combined),
        use_archive,
        bool(reddit_text),
    )
    return combined
