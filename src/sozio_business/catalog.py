from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STOPWORDS = {
    "als",
    "am",
    "an",
    "auf",
    "bei",
    "das",
    "den",
    "der",
    "des",
    "die",
    "ein",
    "eine",
    "es",
    "gibt",
    "hat",
    "hoch",
    "im",
    "in",
    "ist",
    "mit",
    "nach",
    "oder",
    "pro",
    "seit",
    "sich",
    "sind",
    "und",
    "von",
    "was",
    "welche",
    "viele",
    "wie",
    "zu",
    "zum",
    "zur",
}
TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def product_root() -> Path:
    configured = os.environ.get("SOZIO_BUSINESS_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def catalog_path() -> Path:
    configured = os.environ.get("SOZIO_BUSINESS_CATALOG")
    return (
        Path(configured).expanduser().resolve()
        if configured
        else product_root() / "catalog" / "resources.sqlite"
    )


def state_dir() -> Path:
    configured = os.environ.get("SOZIO_BUSINESS_STATE_DIR")
    path = Path(configured).expanduser() if configured else product_root() / "state"
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


@dataclass(frozen=True)
class SearchHit:
    score: float
    profile: dict[str, Any]
    matched_terms: list[str]


class Catalog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = (path or catalog_path()).resolve()
        if not self.path.exists():
            raise RuntimeError(
                f"Missing local catalog: {self.path}. Run scripts/build_catalog.py or install a catalog release."
            )

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def status(self) -> dict[str, Any]:
        with self.connect() as connection:
            metadata = {
                str(row["key"]): json.loads(str(row["value"]))
                for row in connection.execute("SELECT key, value FROM metadata")
            }
            resource_count = int(connection.execute("SELECT COUNT(*) FROM profiles").fetchone()[0])
        return {"path": str(self.path), "resource_count": resource_count, **metadata}

    def profile(self, resource_id: str) -> dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT profile_json FROM profiles WHERE resource_id = ?",
                (resource_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown resource_id: {resource_id}")
        profile = json.loads(str(row["profile_json"]))
        if not isinstance(profile, dict):
            raise RuntimeError(f"Invalid profile JSON for {resource_id}")
        return profile

    def search(
        self,
        question: str,
        *,
        top_k: int = 20,
        publisher: str | None = None,
        format: str | None = None,
        source_system: str | None = None,
        ready_only: bool = True,
    ) -> list[SearchHit]:
        terms = query_terms(question)
        if not terms:
            return []
        filters: list[str] = []
        filter_parameters: list[Any] = []
        if publisher:
            filters.append("p.publisher = ?")
            filter_parameters.append(publisher)
        if format:
            filters.append("lower(p.format) = lower(?)")
            filter_parameters.append(format)
        if source_system:
            filters.append("p.source_system = ?")
            filter_parameters.append(source_system)
        if ready_only:
            filters.append("p.workflow_smoke_passed = 1")
        active_limit = max(0, min(int(top_k), 200))
        candidate_limit = min(max(active_limit * 5, 100), 500)
        match_query = " OR ".join(f"{term}*" for term in terms)
        with self.connect() as connection:
            query = f"""
            SELECT p.profile_json, profiles_fts.title, profiles_fts.publisher,
                   profiles_fts.search_text, profiles_fts.dimension_text,
                   profiles_fts.measure_text, profiles_fts.sample_value_text,
                   profiles_fts.join_keys,
                   bm25(profiles_fts, 0.0, 8.0, 2.0, 1.0, 2.0, 3.0, 0.5, 2.0) AS rank
            FROM profiles_fts
            JOIN profiles AS p ON p.rowid = profiles_fts.rowid
            WHERE profiles_fts MATCH ?
              {' '.join(f'AND {item}' for item in filters)}
            ORDER BY rank
            LIMIT ?
            """
            rows = connection.execute(
                query,
                [match_query, *filter_parameters, candidate_limit],
            ).fetchall()
        ranked = sorted(rows, key=lambda row: _local_rank(row, terms), reverse=True)[:active_limit]
        return [
            SearchHit(
                score=round(_local_rank(row, terms), 6),
                profile=json.loads(str(row["profile_json"])),
                matched_terms=_matched_terms(row, terms),
            )
            for row in ranked
        ]


def normalize_text(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(TOKEN_RE.findall(ascii_text.casefold()))


def query_terms(question: str) -> list[str]:
    terms = []
    for token in normalize_text(question).split():
        if token in STOPWORDS or len(token) < 3:
            continue
        term = _german_search_stem(token)
        if term not in terms:
            terms.append(term)
    return terms


def _german_search_stem(token: str) -> str:
    for suffix in ("ern", "em", "er", "en", "es", "e", "n", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 5:
            return token[: -len(suffix)]
    return token


def _local_rank(row: sqlite3.Row, terms: list[str]) -> float:
    title = normalize_text(row["title"])
    searchable = normalize_text(
        " ".join(
            str(row[field] or "")
            for field in (
                "title",
                "publisher",
                "search_text",
                "dimension_text",
                "measure_text",
                "sample_value_text",
                "join_keys",
            )
        )
    )
    coverage = sum(_term_present(searchable, term) for term in terms)
    title_coverage = sum(_term_present(title, term) for term in terms)
    return coverage * 1000.0 + title_coverage * 100.0 - float(row["rank"])


def _matched_terms(row: sqlite3.Row, terms: list[str]) -> list[str]:
    searchable = normalize_text(
        " ".join(
            str(row[field] or "")
            for field in (
                "title",
                "publisher",
                "search_text",
                "dimension_text",
                "measure_text",
                "sample_value_text",
                "join_keys",
            )
        )
    )
    return [term for term in terms if _term_present(searchable, term)]


def _term_present(searchable: str, term: str) -> bool:
    return any(token.startswith(term) for token in searchable.split())
