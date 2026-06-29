from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from sozio_business.catalog import state_dir
from sozio_business.sources import SourceRecord


def create_scientific_report(
    *,
    title: str,
    research_question: str,
    sections: list[dict[str, str]],
    sources: list[SourceRecord],
    sql_blocks: list[dict[str, str]] | None = None,
    literature: list[dict[str, Any]] | None = None,
    analyses: list[dict[str, Any]] | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    safe_name = _filename(filename or title)
    output = state_dir() / "reports" / f"{safe_name}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {title.strip()}",
        "",
        f"**Forschungsfrage:** {research_question.strip()}",
        "",
    ]
    for section in sections:
        heading = str(section.get("heading") or "").strip()
        content = str(section.get("content") or "").strip()
        if heading and content:
            lines.extend([f"## {heading}", "", content, ""])
    if analyses:
        lines.extend(["## Statistische Analysen", ""])
        for index, analysis in enumerate(analyses, start=1):
            lines.extend([f"### Analyse {index}", "", "```json"])
            lines.extend([json.dumps(analysis, ensure_ascii=False, indent=2, default=str), "```", ""])
    if literature:
        lines.extend(["## Literatur", ""])
        for paper in literature:
            authors = _format_authors(paper.get("authors"))
            lines.append(
                f"- {authors} ({paper.get('publication_year') or 'n.d.'}). "
                f"{paper.get('title')}. {paper.get('doi') or paper.get('landing_page_url') or ''}"
            )
        lines.append("")
    lines.extend(
        [
            "## Datenquellen",
            "",
            "| Ressource | Titel | Quelle |",
            "|---|---|---|",
        ]
    )
    for source in sources:
        lines.append(f"| `{source.resource_id}` | {_cell(source.title)} | {_cell(source.source_url)} |")
    lines.append("")
    if sql_blocks:
        lines.extend(["## Reproduzierbarer SQL-Anhang", ""])
        for block in sql_blocks:
            lines.extend(
                [
                    f"### {block.get('title') or 'SQL'}",
                    "",
                    "```sql",
                    str(block.get("sql") or "").strip(),
                    "```",
                    "",
                ]
            )
    markdown = "\n".join(lines)
    output.write_text(markdown, encoding="utf-8")
    return {
        "status": "created",
        "path": str(output),
        "markdown": markdown,
        "sources": [asdict(source) for source in sources],
    }


def _filename(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß]+", "-", value).strip("-").lower()
    return slug[:100] or "research-report"


def _format_authors(value: Any) -> str:
    if isinstance(value, str):
        return value.strip() or "Unknown author"
    items = value if isinstance(value, list) else [value]
    names = [name for item in items if (name := _author_name(item))]
    return ", ".join(names) or "Unknown author"


def _author_name(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if not isinstance(value, dict):
        return None
    nested = value.get("author")
    if isinstance(nested, dict):
        value = nested
    for key in ("display_name", "name", "full_name"):
        name = value.get(key)
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def _cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")
