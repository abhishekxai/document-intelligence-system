"""Retrieve citable web results from Tavily."""

from dataclasses import dataclass

import httpx


SEARCH_URL = "https://api.tavily.com/search"
MAX_RESULTS = 5


class SearchError(RuntimeError):
    pass


@dataclass(frozen=True)
class WebSource:
    ref: str
    title: str
    url: str
    text: str


def search_web(question: str, api_key: str) -> tuple[WebSource, ...]:
    query = " ".join(question.split())
    if len(query) > 400:
        query = query[:400].rsplit(" ", 1)[0] or query[:400]

    try:
        response = httpx.post(
            SEARCH_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={"query": query, "search_depth": "basic", "max_results": MAX_RESULTS},
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        if status in (401, 403):
            raise SearchError("Tavily rejected the server credentials.") from error
        if status in (429, 432, 433):
            raise SearchError("Tavily's request or usage limit was reached.") from error
        raise SearchError(f"Tavily could not complete the search (HTTP {status}).") from error
    except httpx.RequestError as error:
        raise SearchError("The request to Tavily could not finish. Try again shortly.") from error

    try:
        payload = response.json()
        results = payload["results"]
        if not isinstance(results, list):
            raise TypeError("Expected a list of search results.")
    except (ValueError, TypeError, KeyError) as error:
        raise SearchError("Tavily returned an unreadable search response.") from error

    sources = []
    seen: set[str] = set()
    for result in results[:MAX_RESULTS]:
        if not isinstance(result, dict):
            continue
        url, text, title = (result.get(field) for field in ("url", "content", "title"))
        if not isinstance(url, str) or not isinstance(text, str) or not text.strip():
            continue
        try:
            link = httpx.URL(url)
        except httpx.InvalidURL:
            continue
        if link.scheme not in ("http", "https") or not link.host or link.userinfo or str(link) in seen:
            continue
        seen.add(str(link))
        label = title.strip()[:240] if isinstance(title, str) else ""
        sources.append(WebSource(f"W{len(sources) + 1}", label or link.host, str(link), text.strip()))
    return tuple(sources)
