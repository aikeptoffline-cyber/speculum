"""Web lookups for Speculum, through DuckDuckGo (the ddgs library, MIT).

Requests about news get DuckDuckGo News results; requests that need fresh
facts ("look up", "who won", "latest") get web results. The results are
handed to the model as context. Everything else never touches the web.

Note for the product: DuckDuckGo has no official search API. ddgs reads its
public results pages, so its terms need a legal check before shipping.
"""

from __future__ import annotations

import re

NEWS = re.compile(r"\b(?:news|headlines?)\b", re.IGNORECASE)
SEARCH = re.compile(
    r"\b(?:search|look up|google|who won|score|latest|happening|price of)\b",
    re.IGNORECASE,
)
# Words that make a poor search query: "what's the latest news?" -> "".
FILLER = re.compile(
    r"\b(?:what'?s|what is|what are|tell me|give me|the|latest|news|headlines?|"
    r"any|today'?s?|about|on|in|for|search|look up|google|please)\b|[?!.,]",
    re.IGNORECASE,
)
# Few, short results: on a CPU every extra word of prompt costs time.
NEWS_RESULTS, NEWS_CHARS = 4, 150
WEB_RESULTS, WEB_CHARS = 3, 300
TIMEOUT_SECONDS = 8


def needs_web(request: str) -> bool:
    return bool(NEWS.search(request) or SEARCH.search(request))


def web_context(request: str) -> str | None:
    """Return web results for the request as plain text, or None."""
    from ddgs import DDGS

    topic = " ".join(FILLER.sub(" ", request).split())
    try:
        ddgs = DDGS(timeout=TIMEOUT_SECONDS)
        if NEWS.search(request):
            # "top headlines" finds pages about headlines; this finds real stories.
            results = ddgs.news(topic or "US news today", region="us-en", max_results=NEWS_RESULTS)
            lines = [
                f"- {r['title']} ({r.get('source', '')}, {r.get('date', '')[:10]}): "
                f"{r.get('body', '')[:NEWS_CHARS]}"
                for r in results
            ]
        else:
            results = ddgs.text(topic or request, region="us-en", max_results=WEB_RESULTS)
            lines = [f"- {r['title']}: {r.get('body', '')[:WEB_CHARS]}" for r in results]
    except Exception:  # network trouble or a DuckDuckGo change; answer without it
        return None
    return "\n".join(lines) or None
