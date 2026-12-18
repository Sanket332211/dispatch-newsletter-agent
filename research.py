import concurrent.futures
from threading import Lock
from time import monotonic
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

FEEDS = {
    "arXiv · preprint": ("https://export.arxiv.org/api/query?search_query=cat:cs.AI+AND+ti:%22agent%22"
                         "&sortBy=submittedDate&sortOrder=descending&max_results=20"),
    "TechCrunch": "https://techcrunch.com/category/artificial-intelligence/feed/",
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google Cloud": "https://cloudblog.withgoogle.com/products/ai-machine-learning/rss/",
    "The Decoder": "https://the-decoder.com/feed/",
}


def clean(value):
    return " ".join(BeautifulSoup(value, "html.parser").stripped_strings)


def fetch(item):
    source, url = item
    try:
        response = requests.get(url, timeout=12)
        response.raise_for_status()
        entries = feedparser.parse(response.content).entries
        if not entries:
            raise ValueError("Empty feed")
        rows = []
        for e in entries[:100]:
            stamp = e.get("published_parsed") or e.get("updated_parsed")
            link = urlsplit(e.get("link", ""))
            if source.startswith("arXiv") and link.hostname == "arxiv.org":
                link = link._replace(scheme="https")
            if not stamp or link.scheme != "https" or not link.hostname:
                continue
            title = clean(e.get("title", ""))
            publisher = source
            body = clean(e.get("summary", ""))[:1100]
            if title and len(body) >= 40:
                rows.append(dict(title=title, source=publisher, excerpt=body,
                                 date=datetime(*stamp[:6], tzinfo=timezone.utc).date().isoformat(),
                                 url=urlunsplit(link._replace(fragment=""))))
        return rows, ""
    except Exception as exc:
        return [], f"{source} unavailable ({type(exc).__name__})"


def hacker_news():
    """Use the actual submission text. Never fetch arbitrary user-submitted links."""
    try:
        response = requests.get("https://hn.algolia.com/api/v1/search_by_date",
                                params={"query": "AI agent", "tags": "story", "hitsPerPage": 50},
                                timeout=12)
        response.raise_for_status()
        rows = []
        for hit in response.json()["hits"]:
            text = clean(hit.get("story_text") or "")
            number = str(hit.get("objectID", ""))
            title = clean(hit.get("title") or "")
            if len(text) < 80 or not number.isdigit() or not title:
                continue
            rows.append(dict(title=title, source="Hacker News · community", excerpt=text[:1100],
                             date=hit["created_at"][:10],
                             url="https://news.ycombinator.com/item?id=" + number))
        return rows, ""
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return [], f"Hacker News unavailable ({type(exc).__name__})"


_cache_lock = Lock()
_cache = {}


def collect():
    """Share a ten-minute snapshot across concurrent requests on this worker."""
    with _cache_lock:
        if monotonic() >= _cache.get("expires", 0):
            with concurrent.futures.ThreadPoolExecutor(len(FEEDS) + 1) as pool:
                hn = pool.submit(hacker_news)
                results = list(pool.map(fetch, FEEDS.items())) + [hn.result()]
            rows = [r for batch, _ in results for r in batch]
            _cache.update(expires=monotonic() + (600 if rows else 30), rows=rows,
                          warnings=[w for _, w in results if w])
        return list(_cache["rows"]), list(_cache["warnings"])


def rank(rows, today, goal, days):
    terms = set(re.findall(r"[a-z]{4,}", goal.lower())) - set(
        "create weekly newsletter latest news send subscribers about agents agent".split())
    candidates = []
    for r in rows:
        age = (today - datetime.fromisoformat(r["date"]).date()).days
        title = r["title"].lower()
        content = title + " " + r.get("excerpt", r.get("note", "")).lower()
        match = r"\b(?:agents?|agentic|mcp|codex|claude code|openclaw)\b"
        if not 0 <= age < days or not re.search(match, content):
            continue
        score = (4 * bool(re.search(match, title)) + 5 * (len(r.get("excerpt", r.get("note", ""))) > 80)
                 + 2 * len(terms.intersection(content.split())) - age / 3)
        candidates.append((score, r))
    selected = []
    for _, r in sorted(candidates, key=lambda pair: -pair[0]):
        if any(r["url"] == old["url"] or SequenceMatcher(
                None, r["title"].lower(), old["title"].lower()).ratio() > .72 for old in selected):
            continue
        selected.append(r)
    # Preserve relevance within each publisher, then fill the shortlist in rounds.
    groups = {}
    for row in selected:
        groups.setdefault(row["source"], []).append(row)
    return [group[i] for i in range(20) for group in groups.values() if i < len(group)][:20]
