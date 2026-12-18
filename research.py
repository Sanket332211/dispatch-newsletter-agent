import concurrent.futures
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

FEEDS = {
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
            if not stamp or link.scheme != "https" or not link.hostname:
                continue
            title = clean(e.get("title", ""))
            publisher = e.get("source", {}).get("title", source)
            body = clean(e.get("summary", ""))[:1100]
            if title and len(body) >= 40:
                rows.append(dict(title=title, source=publisher, excerpt=body,
                                 date=datetime(*stamp[:6], tzinfo=timezone.utc).date().isoformat(),
                                 url=urlunsplit(link._replace(fragment=""))))
        return rows, ""
    except Exception as exc:
        return [], f"{source} unavailable ({type(exc).__name__})"


def collect():
    with concurrent.futures.ThreadPoolExecutor(len(FEEDS)) as pool:
        results = list(pool.map(fetch, FEEDS.items()))
    return [r for rows, _ in results for r in rows], [w for _, w in results if w]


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
    return selected[:20]
