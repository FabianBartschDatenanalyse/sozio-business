from __future__ import annotations

from typing import Any

import httpx

OPENALEX_WORKS_URL = "https://api.openalex.org/works"


def search_literature(
    query: str,
    *,
    max_results: int = 12,
    publication_year_from: int | None = None,
    open_access_only: bool = False,
    timeout_seconds: float = 30,
) -> dict[str, Any]:
    result_limit = max(1, min(int(max_results), 50))
    filters: list[str] = []
    if publication_year_from is not None:
        filters.append(f"from_publication_date:{int(publication_year_from)}-01-01")
    if open_access_only:
        filters.append("is_oa:true")
    params: dict[str, Any] = {
        "search": query,
        "per-page": result_limit,
        "sort": "relevance_score:desc",
    }
    if filters:
        params["filter"] = ",".join(filters)
    with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
        response = client.get(
            OPENALEX_WORKS_URL,
            params=params,
            headers={"User-Agent": "sozio-business/0.1 (local research tool)"},
        )
        response.raise_for_status()
        payload = response.json()
    papers = [_paper(item) for item in payload.get("results") or [] if isinstance(item, dict)]
    return {
        "query": query,
        "provider": "openalex",
        "result_count": len(papers),
        "filters": {
            "publication_year_from": publication_year_from,
            "open_access_only": open_access_only,
        },
        "papers": papers,
        "client_instruction": (
            "The MCP client must assess relevance, synthesize findings, identify limitations, "
            "and cite only papers returned here or independently verified."
        ),
    }


def _paper(item: dict[str, Any]) -> dict[str, Any]:
    location = item.get("primary_location") if isinstance(item.get("primary_location"), dict) else {}
    source = location.get("source") if isinstance(location.get("source"), dict) else {}
    open_access = item.get("open_access") if isinstance(item.get("open_access"), dict) else {}
    doi = item.get("doi")
    return {
        "id": item.get("id"),
        "doi": doi,
        "title": item.get("display_name") or item.get("title"),
        "publication_year": item.get("publication_year"),
        "type": item.get("type"),
        "cited_by_count": item.get("cited_by_count"),
        "authors": _authors(item),
        "venue": source.get("display_name"),
        "is_open_access": open_access.get("is_oa"),
        "open_access_url": open_access.get("oa_url") or location.get("pdf_url"),
        "landing_page_url": location.get("landing_page_url") or doi or item.get("id"),
        "abstract": _abstract(item.get("abstract_inverted_index")),
    }


def _authors(item: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for authorship in item.get("authorships") or []:
        author = authorship.get("author") if isinstance(authorship, dict) else None
        if isinstance(author, dict) and author.get("display_name"):
            result.append(str(author["display_name"]))
    return result[:12]


def _abstract(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    positions: list[tuple[int, str]] = []
    for word, indexes in value.items():
        if isinstance(indexes, list):
            positions.extend((index, str(word)) for index in indexes if isinstance(index, int))
    return " ".join(word for _, word in sorted(positions))[:5000] if positions else None
