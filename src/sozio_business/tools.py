from __future__ import annotations

import datetime as dt
import decimal
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

import duckdb

from sozio_business.catalog import Catalog
from sozio_business.demo import import_alpenmarkt_demo
from sozio_business.literature import search_literature as run_literature_search
from sozio_business.privacy import PrivacyPolicy
from sozio_business.private_data import PrivateDataCatalog
from sozio_business.pxweb import PxWebCubeTooLarge, materialize_pxweb
from sozio_business.reports import create_scientific_report as render_scientific_report
from sozio_business.reproduction import reproduction_bundle
from sozio_business.sources import SourceRegistry
from sozio_business.sql import execute_sql as run_sql
from sozio_business.sql import validate_sql as check_sql
from sozio_business.statistics import run_regression as fit_regression
from sozio_business.statistics import run_statistical_test as calculate_statistical_test


class SozioBusinessTools:
    def __init__(
        self,
        *,
        catalog: Catalog | None = None,
        registry: SourceRegistry | None = None,
        private_catalog: PrivateDataCatalog | None = None,
        privacy: PrivacyPolicy | None = None,
    ) -> None:
        self.catalog = catalog or Catalog()
        self.registry = registry or SourceRegistry()
        self.private_catalog = private_catalog or PrivateDataCatalog()
        self.privacy = privacy or PrivacyPolicy()

    def catalog_status(self) -> dict[str, Any]:
        return {
            "public_catalog": self.catalog.status(),
            "private_catalog": self.private_catalog.status(),
            "privacy": self.privacy.status(),
        }

    def private_data_status(self) -> dict[str, Any]:
        return {
            "private_catalog": self.private_catalog.status(),
            "privacy": self.privacy.status(),
            "supported_formats": ["csv", "json", "jsonl", "parquet", "xlsx", "sqlite"],
        }

    def setup_demo_company(self, *, force: bool = False) -> dict[str, Any]:
        return import_alpenmarkt_demo(self, force=force)

    def import_private_source(
        self,
        path: str,
        *,
        title: str | None = None,
        resource_id: str | None = None,
        table_name: str | None = None,
        sheet_name: str | None = None,
        sensitive_columns: list[str] | None = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        return self.private_catalog.import_source(
            path,
            title=title,
            resource_id=resource_id,
            table_name=table_name,
            sheet_name=sheet_name,
            sensitive_columns=sensitive_columns,
            replace=replace,
            registry=self.registry,
        )

    def list_private_sources(self) -> dict[str, Any]:
        resources = []
        for profile in self.private_catalog.list():
            record = self.private_catalog.register(str(profile["resource_id"]), self.registry)
            resources.append({"profile": profile, "source": asdict(record)})
        return {"count": len(resources), "resources": resources}

    def get_private_source_profile(self, resource_id: str) -> dict[str, Any]:
        profile = self.private_catalog.profile(resource_id)
        record = self.private_catalog.register(resource_id, self.registry)
        return {"profile": profile, "source": asdict(record), "privacy": self.privacy.status()}

    def inspect_private_source(
        self,
        resource_id: str,
        *,
        sample_rows: int = 5,
        distinct_columns: list[str] | None = None,
        distinct_limit: int = 20,
    ) -> dict[str, Any]:
        record = self.private_catalog.register(resource_id, self.registry)
        return self.inspect_source(
            record.source_handle,
            sample_rows=sample_rows,
            distinct_columns=distinct_columns,
            distinct_limit=distinct_limit,
        )

    def configure_join_mapping(
        self,
        *,
        left_resource_id: str,
        left_column: str,
        right_resource_id: str,
        right_column: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        self._require_known_column(left_resource_id, left_column)
        self._require_known_column(right_resource_id, right_column)
        return self.private_catalog.configure_join_mapping(
            left_resource_id=left_resource_id,
            left_column=left_column,
            right_resource_id=right_resource_id,
            right_column=right_column,
            notes=notes,
        )

    def list_join_mappings(self) -> dict[str, Any]:
        mappings = self.private_catalog.join_mappings()
        return {"count": len(mappings), "mappings": mappings}

    def suggest_join_mappings(
        self,
        resource_ids: list[str],
        *,
        max_suggestions: int = 20,
    ) -> dict[str, Any]:
        profiles = [
            (
                self.private_catalog.profile(resource_id)
                if resource_id.startswith("private:")
                else self.catalog.profile(resource_id)
            )
            for resource_id in dict.fromkeys(resource_ids)
        ]
        suggestions = self.private_catalog.suggest_join_mappings(
            profiles,
            max_suggestions=max_suggestions,
        )
        self.private_catalog.audit(
            "join_mappings_suggested",
            resource_ids=list(dict.fromkeys(resource_ids)),
            suggestion_count=len(suggestions),
        )
        return {
            "count": len(suggestions),
            "suggestions": suggestions,
            "confirmation": "Call configure_join_mapping after reviewing key types, grain, and cardinality.",
        }

    def search_all_resources(
        self,
        question: str,
        *,
        public_top_k: int = 20,
        public_max_resources: int = 10,
        private_max_resources: int = 10,
        ready_only: bool = True,
    ) -> dict[str, Any]:
        public = self.search_resources(
            question,
            top_k=public_top_k,
            max_resources=public_max_resources,
            ready_only=ready_only,
        )
        private_hits = self.private_catalog.search(question, limit=private_max_resources)
        private = []
        for hit in private_hits:
            profile = hit["profile"]
            record = self.private_catalog.register(str(profile["resource_id"]), self.registry)
            private.append(
                {
                    "score": hit["score"],
                    "matched_terms": hit["matched_terms"],
                    "profile": profile,
                    "source": asdict(record),
                }
            )
        return {
            "question": question,
            "public": public,
            "private": {"returned_count": len(private), "resources": private},
            "join_mappings": self.private_catalog.join_mappings(),
            "privacy": self.privacy.status(),
        }

    def get_combined_context_bundle(
        self,
        question: str,
        *,
        public_resource_ids: list[str] | None = None,
        private_resource_ids: list[str] | None = None,
        public_top_k: int = 20,
        max_resources_each: int = 10,
    ) -> dict[str, Any]:
        search = None
        public_ids = list(public_resource_ids or [])
        private_ids = list(private_resource_ids or [])
        if not public_ids and not private_ids:
            search = self.search_all_resources(
                question,
                public_top_k=public_top_k,
                public_max_resources=max_resources_each,
                private_max_resources=max_resources_each,
            )
            public_ids = [
                str(item["resource_id"])
                for item in search["public"]["resources"]
            ]
            private_ids = [
                str(item["profile"]["resource_id"])
                for item in search["private"]["resources"]
            ]
        public_resources = []
        private_resources = []
        sources = []
        for resource_id in public_ids:
            profile = self.catalog.profile(resource_id)
            record = self.registry.register_profile(profile)
            public_resources.append(_planning_profile(profile, include_values=True))
            if record:
                sources.append(asdict(record))
        for resource_id in private_ids:
            profile = self.private_catalog.profile(resource_id)
            record = self.private_catalog.register(resource_id, self.registry)
            private_resources.append(profile)
            sources.append(asdict(record))
        selected = set(public_ids) | set(private_ids)
        mappings = [
            mapping
            for mapping in self.private_catalog.join_mappings()
            if mapping["left_resource_id"] in selected and mapping["right_resource_id"] in selected
        ]
        suggestions = self.private_catalog.suggest_join_mappings(
            [*public_resources, *private_resources],
            max_suggestions=20,
        )
        return {
            "question": question,
            "context_type": "sozio_business_private_public_context",
            "public_resources": public_resources,
            "private_resources": private_resources,
            "sources": sources,
            "join_mappings": mappings,
            "join_suggestions": suggestions,
            "search": search,
            "privacy": self.privacy.status(),
            "client_responsibilities": [
                "Confirm business definitions, table grain, key type, and join cardinality.",
                "Do not send direct identifiers or unnecessary row-level data to a remote model.",
                "Write and review read-only SQL before execution.",
                "Check denominators, missingness, selection effects, and statistical assumptions.",
                "Treat regression as associational unless an identification strategy is justified.",
            ],
        }

    def remove_private_source(self, resource_id: str) -> dict[str, Any]:
        return self.private_catalog.remove(resource_id, self.registry)

    def search_resources(
        self,
        question: str,
        *,
        top_k: int = 20,
        max_resources: int = 10,
        publisher: str | None = None,
        format: str | None = None,
        source_system: str | None = None,
        ready_only: bool = True,
    ) -> dict[str, Any]:
        hits = self.catalog.search(
            question,
            top_k=top_k,
            publisher=publisher,
            format=format,
            source_system=source_system,
            ready_only=ready_only,
        )
        resources = []
        for hit in hits[: max(0, int(max_resources))]:
            record = self.registry.register_profile(hit.profile)
            resources.append(
                {
                    **_planning_profile(hit.profile),
                    "score": hit.score,
                    "matched_terms": hit.matched_terms,
                    "source": asdict(record) if record else _public_source(hit.profile),
                }
            )
        return {
            "question": question,
            "search_engine": "sqlite_fts5",
            "catalog_size": self.catalog.status()["resource_count"],
            "returned_count": len(resources),
            "resources": resources,
        }

    def get_resource_profile(self, resource_id: str) -> dict[str, Any]:
        profile = self.catalog.profile(resource_id)
        record = self.registry.register_profile(profile)
        return {
            "resource": profile,
            "source": asdict(record) if record else _public_source(profile),
        }

    def get_context_bundle(
        self,
        question: str,
        *,
        resource_ids: list[str] | None = None,
        top_k: int = 20,
        max_resources: int = 10,
    ) -> dict[str, Any]:
        search = None
        selected_ids = resource_ids
        if not selected_ids:
            search = self.search_resources(
                question,
                top_k=top_k,
                max_resources=max_resources,
            )
            selected_ids = [str(item["resource_id"]) for item in search["resources"]]
        profiles = [self.catalog.profile(resource_id) for resource_id in selected_ids]
        sources = []
        for profile in profiles:
            record = self.registry.register_profile(profile)
            if record:
                sources.append(asdict(record))
        return {
            "question": question,
            "context_type": "sozio_business_local_profiles",
            "resources": [_planning_profile(profile, include_values=True) for profile in profiles],
            "sources": sources,
            "search": search,
            "client_responsibilities": [
                "Define the empirical estimand and required resource roles.",
                "Inspect source schemas and codes before writing SQL.",
                "Check grain and key coding before every join.",
                "Write and review SQL, statistical specifications, and interpretation.",
                "Report uncertainty, limitations, sources, and reproducibility details.",
            ],
        }

    def materialize_resource(
        self,
        resource_id: str,
        *,
        scope: dict[str, list[str]] | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        profile = self.catalog.profile(resource_id)
        source = profile.get("source") or {}
        if str(source.get("access_method")) != "pxweb_api":
            return {
                "status": "not_pxweb_api",
                "resource_id": resource_id,
                "message": "This resource is registered directly and does not need PXWeb materialization.",
            }
        api_url = str(source.get("api_url") or source.get("source_url") or "")
        try:
            cube = materialize_pxweb(api_url, scope=scope, force=force)
        except PxWebCubeTooLarge as exc:
            return {
                "status": "too_large",
                "resource_id": resource_id,
                "cell_count": exc.cell_count,
                "cell_limit": exc.cell_limit,
                "message": str(exc),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "failed",
                "resource_id": resource_id,
                "error": str(exc)[:2000],
                "exception_type": exc.__class__.__name__,
            }
        record = self.registry.register_materialized(
            profile,
            parquet_path=cube.parquet_path,
            columns=cube.columns,
            metadata={"cell_count": cube.cell_count, "scoped": cube.scoped},
        )
        return {
            "status": "materialized",
            "resource_id": resource_id,
            "source": asdict(record),
            "row_count": cube.row_count,
            "columns": cube.columns,
            "cell_count": cube.cell_count,
            "cached": cube.cached,
            "scoped": cube.scoped,
        }

    def inspect_source(
        self,
        source_handle: str,
        *,
        sample_rows: int = 5,
        distinct_columns: list[str] | None = None,
        distinct_limit: int = 20,
    ) -> dict[str, Any]:
        record = self.registry.get(source_handle)
        if record.metadata.get("private") and self.privacy.mode != "standard":
            sample_rows = 0
            distinct_columns = []
        connection = duckdb.connect(":memory:")
        try:
            schema_rows = connection.execute(f"DESCRIBE SELECT * FROM {record.duckdb_reader}").fetchall()
            sample_result = connection.execute(
                f"SELECT * FROM {record.duckdb_reader} LIMIT {max(0, int(sample_rows))}"
            )
            sample = _rows(sample_result)
            distinct: dict[str, list[Any]] = {}
            available = {str(row[0]) for row in schema_rows}
            for column in distinct_columns or []:
                if column not in available:
                    raise ValueError(f"Unknown column: {column}")
                quoted = '"' + column.replace('"', '""') + '"'
                values = connection.execute(
                    f"SELECT DISTINCT {quoted} FROM {record.duckdb_reader} "
                    f"WHERE {quoted} IS NOT NULL ORDER BY 1 LIMIT {max(1, int(distinct_limit))}"
                ).fetchall()
                distinct[column] = [_json_safe(row[0]) for row in values]
        finally:
            connection.close()
        result = {
            "source": asdict(record),
            "schema": [
                {"column_name": row[0], "column_type": row[1], "null": row[2]}
                for row in schema_rows
            ],
            "sample_rows": sample,
            "distinct_values": distinct,
        }
        protected = self.privacy.protect_inspection(record, result)
        if record.metadata.get("private"):
            self.private_catalog.audit(
                "private_source_inspected",
                resource_id=record.resource_id,
                privacy_mode=self.privacy.mode,
                sample_rows_returned=len(protected.get("sample_rows") or []),
                distinct_columns_requested=distinct_columns or [],
            )
        return protected

    def validate_sql(self, sql: str, *, source_handles: list[str]) -> dict[str, Any]:
        return check_sql(sql, [self.registry.get(handle) for handle in source_handles])

    def execute_sql(
        self,
        sql: str,
        *,
        source_handles: list[str],
        limit: int | None = None,
    ) -> dict[str, Any]:
        sources = [self.registry.get(handle) for handle in source_handles]
        references = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sql)
        blocked = self.privacy.reject_sensitive_analysis(sources, references)
        if blocked:
            self.private_catalog.audit(
                "private_sql_blocked",
                resource_ids=[source.resource_id for source in sources if source.metadata.get("private")],
                privacy_mode=self.privacy.mode,
                blocked_columns=blocked["blocked_columns"],
            )
            return blocked
        effective_limit = self.privacy.private_limit(sources, limit)
        result = run_sql(
            sql,
            sources,
            limit=effective_limit,
        )
        protected = self.privacy.protect_sql_result(sources, result)
        if any(source.metadata.get("private") for source in sources):
            self.private_catalog.audit(
                "private_sql_executed",
                resource_ids=[source.resource_id for source in sources if source.metadata.get("private")],
                privacy_mode=self.privacy.mode,
                status=protected.get("status"),
                row_count=len(protected.get("rows") or []),
                removed_sensitive_columns=(protected.get("privacy") or {}).get(
                    "removed_sensitive_columns", []
                ),
            )
        return protected

    def run_regression(
        self,
        sql: str,
        *,
        source_handles: list[str],
        formula: str,
        model: str = "ols",
        covariance: str = "HC3",
    ) -> dict[str, Any]:
        sources = [self.registry.get(handle) for handle in source_handles]
        references = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", f"{sql} {formula}")
        blocked = self.privacy.reject_sensitive_analysis(sources, references)
        if blocked:
            return blocked
        return fit_regression(
            sql=sql,
            sources=sources,
            formula=formula,
            model=model,
            covariance=covariance,
        )

    def run_statistical_test(
        self,
        sql: str,
        *,
        source_handles: list[str],
        test: str,
        column_x: str,
        column_y: str,
    ) -> dict[str, Any]:
        sources = [self.registry.get(handle) for handle in source_handles]
        blocked = self.privacy.reject_sensitive_analysis(
            sources,
            [column_x, column_y, *re.findall(r"[A-Za-z_][A-Za-z0-9_]*", sql)],
        )
        if blocked:
            return blocked
        return calculate_statistical_test(
            sql=sql,
            sources=sources,
            test=test,
            column_x=column_x,
            column_y=column_y,
        )

    def search_literature(
        self,
        query: str,
        *,
        max_results: int = 12,
        publication_year_from: int | None = None,
        open_access_only: bool = False,
    ) -> dict[str, Any]:
        return run_literature_search(
            query,
            max_results=max_results,
            publication_year_from=publication_year_from,
            open_access_only=open_access_only,
        )

    def create_scientific_report(
        self,
        *,
        title: str,
        research_question: str,
        sections: list[dict[str, str]],
        source_handles: list[str],
        sql_blocks: list[dict[str, str]] | None = None,
        literature: list[dict[str, Any]] | None = None,
        analyses: list[dict[str, Any]] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        return render_scientific_report(
            title=title,
            research_question=research_question,
            sections=sections,
            sources=[self.registry.get(handle) for handle in source_handles],
            sql_blocks=sql_blocks,
            literature=literature,
            analyses=analyses,
            filename=filename,
        )

    def format_reproduction_bundle(
        self,
        *,
        question: str,
        sql: str,
        source_handles: list[str],
        rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return reproduction_bundle(
            question=question,
            sql=sql,
            sources=[self.registry.get(handle) for handle in source_handles],
            rows=rows,
        )

    def _require_known_column(self, resource_id: str, column: str) -> None:
        if resource_id.startswith("private:"):
            profile = self.private_catalog.profile(resource_id)
            available = {str(item["name"]) for item in profile["columns"]}
        else:
            profile = self.catalog.profile(resource_id)
            available = {str(item) for item in profile.get("columns") or []}
            available.update(str(item) for item in profile.get("dimensions") or [])
            available.update(str(item) for item in profile.get("measures") or [])
        if column not in available:
            raise ValueError(
                f"Unknown column {column!r} for {resource_id}. Available: {sorted(available)}"
            )


def _planning_profile(profile: dict[str, Any], *, include_values: bool = False) -> dict[str, Any]:
    keys = (
        "resource_id",
        "title",
        "publisher",
        "source_system",
        "content_type",
        "analytical_suitability",
        "dimensions",
        "measures",
        "columns",
        "geo_levels",
        "years",
        "units",
        "join_keys",
        "semantic_warnings",
        "readiness",
    )
    result = {key: profile.get(key) for key in keys}
    result["source"] = _public_source(profile)
    if include_values:
        result["value_summaries"] = profile.get("value_summaries") or {}
    return result


def _public_source(profile: dict[str, Any]) -> dict[str, Any]:
    source = profile.get("source") or {}
    return {
        "resource_id": profile.get("resource_id"),
        "source_url": source.get("source_url"),
        "api_url": source.get("api_url"),
        "landing_page_url": source.get("landing_page_url"),
        "format": source.get("format"),
        "access_method": source.get("access_method"),
        "materialization_required": source.get("access_method") == "pxweb_api",
    }


def _rows(result: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    columns = [item[0] for item in result.description or []]
    return [
        {column: _json_safe(value) for column, value in zip(columns, row, strict=False)}
        for row in result.fetchall()
    ]


def _json_safe(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime, dt.time, decimal.Decimal, Path)):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    return value
