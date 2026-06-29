from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from sozio_business.catalog import normalize_text, state_dir
from sozio_business.sources import SourceRecord, SourceRegistry, source_handle, sql_literal

SUPPORTED_SUFFIXES = {".csv", ".json", ".jsonl", ".parquet", ".pq", ".xlsx", ".sqlite", ".db"}
SENSITIVE_PATTERNS = (
    "ahv",
    "birth",
    "customer",
    "email",
    "employee",
    "firstname",
    "iban",
    "lastname",
    "mail",
    "name_person",
    "phone",
    "salary",
    "social_security",
    "telephone",
)
JOIN_KEY_PATTERNS = (
    "bfs",
    "canton",
    "gemeinde nummer",
    "gemeindenummer",
    "municipality code",
    "municipality id",
    "municipality number",
    "noga",
    "plz",
    "postal",
    "region",
    "store_id",
    "year",
    "date",
    "month",
)
JOIN_KEY_ALIASES = {
    "bfs_municipality_id": ("bfs", "gemeindenummer", "gemeinde nummer", "municipality id", "municipality code"),
    "canton_code": ("kanton", "canton"),
    "postal_code": ("plz", "postal"),
    "noga_code": ("noga",),
    "year": ("jahr", "year"),
    "month": ("monat", "month"),
    "date": ("datum", "date"),
    "region": ("region",),
}


class PrivateDataCatalog:
    def __init__(self, path: Path | None = None) -> None:
        root = state_dir() / "private"
        self.path = (path or root / "catalog.sqlite").resolve()
        self.source_dir = self.path.parent / "sources"
        self.audit_path = self.path.parent / "audit.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.source_dir.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _initialize(self) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS private_resources (
                    resource_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    original_path TEXT NOT NULL,
                    parquet_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    profile_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS join_mappings (
                    mapping_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    left_resource_id TEXT NOT NULL,
                    left_column TEXT NOT NULL,
                    right_resource_id TEXT NOT NULL,
                    right_column TEXT NOT NULL,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(left_resource_id, left_column, right_resource_id, right_column)
                );
                """
            )

    def import_source(
        self,
        path: str,
        *,
        title: str | None = None,
        resource_id: str | None = None,
        table_name: str | None = None,
        sheet_name: str | None = None,
        sensitive_columns: list[str] | None = None,
        replace: bool = False,
        registry: SourceRegistry | None = None,
    ) -> dict[str, Any]:
        original = Path(path).expanduser().resolve()
        if not original.is_file():
            raise FileNotFoundError(f"Private source does not exist: {original}")
        suffix = original.suffix.casefold()
        if suffix not in SUPPORTED_SUFFIXES:
            raise ValueError(f"Unsupported private source format: {suffix}")
        digest = _sha256(original)
        active_id = resource_id or f"private:{_slug(title or original.stem)}:{digest[:12]}"
        if not active_id.startswith("private:"):
            active_id = f"private:{active_id}"
        existing = self._row(active_id)
        if existing and not replace:
            raise ValueError(f"Private resource already exists: {active_id}")

        parquet_path = (self.source_dir / f"{_slug(active_id)}.parquet").resolve()
        _normalize_to_parquet(
            original,
            parquet_path,
            table_name=table_name,
            sheet_name=sheet_name,
        )
        profile = _profile_parquet(
            parquet_path,
            resource_id=active_id,
            title=title or original.stem,
            original_path=original,
            sha256=digest,
            explicit_sensitive=sensitive_columns or [],
        )
        created_at = datetime.now(UTC).isoformat()
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO private_resources
                    (resource_id, title, original_path, parquet_path, sha256, row_count, profile_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    active_id,
                    profile["title"],
                    str(original),
                    str(parquet_path),
                    digest,
                    profile["row_count"],
                    json.dumps(profile, ensure_ascii=False),
                    created_at,
                ),
            )
        record = self.register(active_id, registry or SourceRegistry())
        self.audit(
            "private_source_imported",
            resource_id=active_id,
            format=suffix.lstrip("."),
            row_count=profile["row_count"],
            sha256=digest,
            sensitive_columns=profile["sensitive_columns"],
        )
        return {"status": "imported", "profile": profile, "source": _record_dict(record)}

    def status(self) -> dict[str, Any]:
        with sqlite3.connect(self.path) as connection:
            resource_count = int(connection.execute("SELECT COUNT(*) FROM private_resources").fetchone()[0])
            row_count = int(
                connection.execute("SELECT COALESCE(SUM(row_count), 0) FROM private_resources").fetchone()[0]
            )
            mapping_count = int(connection.execute("SELECT COUNT(*) FROM join_mappings").fetchone()[0])
        audit_event_count = 0
        if self.audit_path.exists():
            with self.audit_path.open(encoding="utf-8") as file:
                audit_event_count = sum(1 for line in file if line.strip())
        return {
            "path": str(self.path),
            "source_directory": str(self.source_dir),
            "resource_count": resource_count,
            "total_rows": row_count,
            "join_mapping_count": mapping_count,
            "audit_path": str(self.audit_path),
            "audit_event_count": audit_event_count,
        }

    def list(self) -> list[dict[str, Any]]:
        with sqlite3.connect(self.path) as connection:
            rows = connection.execute(
                "SELECT profile_json FROM private_resources ORDER BY title, resource_id"
            ).fetchall()
        return [json.loads(str(row[0])) for row in rows]

    def profile(self, resource_id: str) -> dict[str, Any]:
        row = self._row(resource_id)
        if row is None:
            raise KeyError(f"Unknown private resource_id: {resource_id}")
        return json.loads(str(row["profile_json"]))

    def register(self, resource_id: str, registry: SourceRegistry) -> SourceRecord:
        profile = self.profile(resource_id)
        path = Path(profile["parquet_path"]).as_posix()
        record = SourceRecord(
            source_handle=source_handle(resource_id, path),
            resource_id=resource_id,
            title=str(profile["title"]),
            source_url=path,
            duckdb_reader=f"read_parquet({sql_literal(Path(path).as_posix())})",
            format="parquet",
            access_method="private_local",
            columns=[str(column["name"]) for column in profile["columns"]],
            metadata={
                "private": True,
                "sensitive_columns": profile["sensitive_columns"],
                "join_keys": profile["join_keys"],
            },
        )
        registry.records[record.source_handle] = record
        registry.save()
        return record

    def search(self, query: str, *, limit: int = 10) -> list[dict[str, Any]]:
        terms = [term for term in normalize_text(query).split() if len(term) >= 3]
        ranked = []
        for profile in self.list():
            searchable = normalize_text(
                " ".join(
                    [
                        str(profile["title"]),
                        " ".join(str(column["name"]) for column in profile["columns"]),
                        " ".join(profile["join_keys"]),
                    ]
                )
            )
            tokens = searchable.split()
            matched = [term for term in terms if any(token.startswith(term) for token in tokens)]
            title = normalize_text(profile["title"])
            title_matches = sum(any(token.startswith(term) for token in title.split()) for term in terms)
            if matched:
                ranked.append((len(matched) * 100 + title_matches * 10, profile, matched))
        ranked.sort(key=lambda item: (-item[0], str(item[1]["title"])))
        return [
            {"score": score, "matched_terms": matched, "profile": profile}
            for score, profile, matched in ranked[: max(0, min(int(limit), 100))]
        ]

    def configure_join_mapping(
        self,
        *,
        left_resource_id: str,
        left_column: str,
        right_resource_id: str,
        right_column: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if left_resource_id.startswith("private:"):
            _require_column(self.profile(left_resource_id), left_column)
        if right_resource_id.startswith("private:"):
            _require_column(self.profile(right_resource_id), right_column)
        created_at = datetime.now(UTC).isoformat()
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO join_mappings
                    (left_resource_id, left_column, right_resource_id, right_column, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (left_resource_id, left_column, right_resource_id, right_column, notes, created_at),
            )
        self.audit(
            "join_mapping_confirmed",
            left_resource_id=left_resource_id,
            left_column=left_column,
            right_resource_id=right_resource_id,
            right_column=right_column,
        )
        return {
            "status": "configured",
            "review_status": "confirmed",
            "left_resource_id": left_resource_id,
            "left_column": left_column,
            "right_resource_id": right_resource_id,
            "right_column": right_column,
            "notes": notes,
        }

    def join_mappings(self) -> list[dict[str, Any]]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute("SELECT * FROM join_mappings ORDER BY mapping_id").fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]

    def suggest_join_mappings(
        self,
        profiles: list[dict[str, Any]],
        *,
        max_suggestions: int = 20,
    ) -> list[dict[str, Any]]:
        confirmed = {
            (
                item["left_resource_id"],
                item["left_column"],
                item["right_resource_id"],
                item["right_column"],
            )
            for item in self.join_mappings()
        }
        candidates: list[dict[str, Any]] = []
        for left_index, left in enumerate(profiles):
            for right in profiles[left_index + 1 :]:
                if not (
                    str(left["resource_id"]).startswith("private:")
                    or str(right["resource_id"]).startswith("private:")
                ):
                    continue
                for left_column in _profile_columns(left):
                    left_semantic = _join_semantic(left_column)
                    if left_semantic is None:
                        continue
                    for right_column in _profile_columns(right):
                        if left_semantic != _join_semantic(right_column):
                            continue
                        key = (
                            str(left["resource_id"]),
                            left_column,
                            str(right["resource_id"]),
                            right_column,
                        )
                        reverse_key = (key[2], key[3], key[0], key[1])
                        is_confirmed = key in confirmed or reverse_key in confirmed
                        candidates.append(
                            {
                                "left_resource_id": key[0],
                                "left_column": key[1],
                                "right_resource_id": key[2],
                                "right_column": key[3],
                                "semantic_key": left_semantic,
                                "confidence": (
                                    "high"
                                    if normalize_text(left_column) == normalize_text(right_column)
                                    else "medium"
                                ),
                                "reason": f"Both columns represent {left_semantic}.",
                                "review_status": "confirmed" if is_confirmed else "suggested",
                                "requires_confirmation": not is_confirmed,
                            }
                        )
        candidates.sort(
            key=lambda item: (
                item["requires_confirmation"],
                item["confidence"] != "high",
                item["left_resource_id"],
                item["right_resource_id"],
                item["left_column"],
            )
        )
        return candidates[: max(0, min(int(max_suggestions), 100))]

    def remove(self, resource_id: str, registry: SourceRegistry) -> dict[str, Any]:
        profile = self.profile(resource_id)
        parquet = Path(profile["parquet_path"]).resolve()
        allowed_root = self.source_dir.resolve()
        if parquet.parent != allowed_root:
            raise RuntimeError(f"Refusing to remove private file outside source directory: {parquet}")
        with sqlite3.connect(self.path) as connection:
            connection.execute("DELETE FROM private_resources WHERE resource_id = ?", (resource_id,))
            connection.execute(
                "DELETE FROM join_mappings WHERE left_resource_id = ? OR right_resource_id = ?",
                (resource_id, resource_id),
            )
        parquet.unlink(missing_ok=True)
        registry.unregister_resource(resource_id)
        self.audit("private_source_removed", resource_id=resource_id)
        return {"status": "removed", "resource_id": resource_id}

    def audit(self, event: str, **details: Any) -> None:
        payload = {"timestamp": datetime.now(UTC).isoformat(), "event": event, **details}
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")

    def _row(self, resource_id: str) -> sqlite3.Row | None:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute(
                "SELECT * FROM private_resources WHERE resource_id = ?",
                (resource_id,),
            ).fetchone()
        finally:
            connection.close()


def _normalize_to_parquet(
    source: Path,
    destination: Path,
    *,
    table_name: str | None,
    sheet_name: str | None,
) -> None:
    suffix = source.suffix.casefold()
    destination.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(":memory:")
    try:
        if suffix in {".xlsx"}:
            frame = pd.read_excel(source, sheet_name=sheet_name or 0)
            connection.register("private_input", frame)
            reader = "private_input"
        elif suffix in {".sqlite", ".db"}:
            sqlite_connection = sqlite3.connect(source)
            try:
                tables = [
                    str(row[0])
                    for row in sqlite_connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    )
                ]
                active_table = table_name or (tables[0] if tables else None)
                if active_table not in tables:
                    raise ValueError(f"Unknown or missing SQLite table. Available: {tables}")
                quoted = '"' + active_table.replace('"', '""') + '"'
                frame = pd.read_sql_query(f"SELECT * FROM {quoted}", sqlite_connection)
            finally:
                sqlite_connection.close()
            connection.register("private_input", frame)
            reader = "private_input"
        else:
            literal = sql_literal(source.as_posix())
            if suffix in {".parquet", ".pq"}:
                reader = f"read_parquet({literal})"
            elif suffix in {".json", ".jsonl"}:
                reader = f"read_json_auto({literal})"
            else:
                reader = f"read_csv_auto({literal}, ignore_errors=true)"
        connection.execute(
            f"COPY (SELECT * FROM {reader}) TO {sql_literal(destination.as_posix())} (FORMAT PARQUET)"
        )
    finally:
        connection.close()


def _profile_parquet(
    path: Path,
    *,
    resource_id: str,
    title: str,
    original_path: Path,
    sha256: str,
    explicit_sensitive: list[str],
) -> dict[str, Any]:
    connection = duckdb.connect(":memory:")
    reader = f"read_parquet({sql_literal(path.as_posix())})"
    try:
        schema = connection.execute(f"DESCRIBE SELECT * FROM {reader}").fetchall()
        row_count = int(connection.execute(f"SELECT COUNT(*) FROM {reader}").fetchone()[0])
        columns = []
        for name, data_type, *_ in schema:
            quoted = '"' + str(name).replace('"', '""') + '"'
            null_count = int(
                connection.execute(
                    f"SELECT COUNT(*) FILTER (WHERE {quoted} IS NULL) FROM {reader}"
                ).fetchone()[0]
            )
            distinct_count = int(
                connection.execute(f"SELECT COUNT(DISTINCT {quoted}) FROM {reader}").fetchone()[0]
            )
            column = {
                "name": str(name),
                "type": str(data_type),
                "null_count": null_count,
                "missing_rate": (null_count / row_count) if row_count else 0.0,
                "distinct_count": distinct_count,
                "is_unique": bool(row_count and null_count == 0 and distinct_count == row_count),
            }
            if _numeric_type(str(data_type)):
                minimum, maximum = connection.execute(
                    f"SELECT MIN({quoted}), MAX({quoted}) FROM {reader}"
                ).fetchone()
                column["min"] = minimum
                column["max"] = maximum
            if _looks_temporal(str(name), str(data_type)):
                minimum, maximum = connection.execute(
                    f"SELECT MIN(TRY_CAST({quoted} AS DATE)), MAX(TRY_CAST({quoted} AS DATE)) FROM {reader}"
                ).fetchone()
                if minimum is not None or maximum is not None:
                    column["time_from"] = str(minimum) if minimum is not None else None
                    column["time_to"] = str(maximum) if maximum is not None else None
            columns.append(column)
    finally:
        connection.close()
    names = [str(column["name"]) for column in columns]
    inferred_sensitive = [
        name for name in names if any(pattern in normalize_text(name) for pattern in SENSITIVE_PATTERNS)
    ]
    sensitive = sorted(set(explicit_sensitive) | set(inferred_sensitive))
    unknown_sensitive = sorted(set(sensitive) - set(names))
    if unknown_sensitive:
        raise ValueError(f"Unknown sensitive columns: {unknown_sensitive}")
    join_keys = [
        name
        for name in names
        if any(normalize_text(pattern) in normalize_text(name) for pattern in JOIN_KEY_PATTERNS)
    ]
    for column in columns:
        column["sensitivity"] = "sensitive" if column["name"] in sensitive else "business"
    key_candidates = [
        str(column["name"])
        for column in columns
        if column["is_unique"] and column["name"] not in sensitive
    ]
    temporal_columns = [
        {
            "column": str(column["name"]),
            "time_from": column.get("time_from"),
            "time_to": column.get("time_to"),
        }
        for column in columns
        if "time_from" in column or "time_to" in column
    ]
    return {
        "resource_id": resource_id,
        "title": title,
        "source_system": "private_local",
        "content_type": "private_table",
        "original_path": str(original_path),
        "parquet_path": str(path),
        "sha256": sha256,
        "row_count": row_count,
        "columns": columns,
        "sensitive_columns": sensitive,
        "join_keys": join_keys,
        "key_candidates": key_candidates,
        "time_coverage": temporal_columns,
        "created_at": datetime.now(UTC).isoformat(),
    }


def _require_column(profile: dict[str, Any], column: str) -> None:
    available = {str(item["name"]) for item in profile["columns"]}
    if column not in available:
        raise ValueError(f"Unknown column {column!r} for {profile['resource_id']}. Available: {sorted(available)}")


def _numeric_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(
        token in upper
        for token in ("BIGINT", "DECIMAL", "DOUBLE", "FLOAT", "HUGEINT", "INTEGER", "REAL", "SMALLINT", "TINYINT")
    )


def _looks_temporal(name: str, data_type: str) -> bool:
    normalized = normalize_text(name)
    return "DATE" in data_type.upper() or "TIME" in data_type.upper() or any(
        token in normalized for token in ("date", "datum", "month", "monat")
    )


def _profile_columns(profile: dict[str, Any]) -> list[str]:
    return [
        str(item["name"]) if isinstance(item, dict) else str(item)
        for item in profile.get("columns") or []
    ]


def _join_semantic(column: str) -> str | None:
    normalized = normalize_text(column)
    for semantic, aliases in JOIN_KEY_ALIASES.items():
        if any(normalize_text(alias) in normalized for alias in aliases):
            return semantic
    if normalized.endswith(" id") or normalized.endswith("_id"):
        return f"internal_id:{normalized}"
    return None


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()[:100] or "private-source"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _record_dict(record: SourceRecord) -> dict[str, Any]:
    return {
        "source_handle": record.source_handle,
        "resource_id": record.resource_id,
        "title": record.title,
        "source_url": record.source_url,
        "duckdb_reader": record.duckdb_reader,
        "format": record.format,
        "access_method": record.access_method,
        "columns": record.columns,
        "metadata": record.metadata,
    }
