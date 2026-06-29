from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from sozio_business.tools import SozioBusinessTools


def create_server(tools: SozioBusinessTools | None = None) -> FastMCP:
    active = tools or SozioBusinessTools()
    server = FastMCP(
        "sozio-business",
        instructions=(
            "Local research tools for combining private company data with Swiss open data. "
            "The MCP client must formulate the research question, classify sensitive data, select resources, "
            "inspect schemas, confirm joins, write and review SQL, choose statistical specifications, "
            "synthesize literature, interpret results, and draft report sections. "
            "The server performs deterministic retrieval, data access, computation, and formatting only. "
            "It never calls an LLM and has no answer_question tool. Protected mode suppresses private samples, "
            "sensitive output columns, and result groups below the configured threshold."
        ),
    )

    @server.tool()
    def catalog_status() -> dict[str, Any]:
        """Return public/private catalog and privacy status."""
        return active.catalog_status()

    @server.tool()
    def private_data_status() -> dict[str, Any]:
        """Return private catalog, supported formats, and active privacy policy."""
        return active.private_data_status()

    @server.tool()
    def setup_demo_company(force: bool = False) -> dict[str, Any]:
        """Generate and import the synthetic AlpenMarkt AG demonstration company."""
        return active.setup_demo_company(force=force)

    @server.tool()
    def import_private_source(
        path: str,
        title: str | None = None,
        resource_id: str | None = None,
        table_name: str | None = None,
        sheet_name: str | None = None,
        sensitive_columns: list[str] | None = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        """Import and profile a local CSV, JSON, Parquet, XLSX, or SQLite table."""
        return active.import_private_source(
            path,
            title=title,
            resource_id=resource_id,
            table_name=table_name,
            sheet_name=sheet_name,
            sensitive_columns=sensitive_columns,
            replace=replace,
        )

    @server.tool()
    def list_private_sources() -> dict[str, Any]:
        """List local private profiles and registered source handles."""
        return active.list_private_sources()

    @server.tool()
    def get_private_source_profile(resource_id: str) -> dict[str, Any]:
        """Return one private profile, source handle, and privacy status."""
        return active.get_private_source_profile(resource_id)

    @server.tool()
    def inspect_private_source(
        resource_id: str,
        sample_rows: int = 5,
        distinct_columns: list[str] | None = None,
        distinct_limit: int = 20,
    ) -> dict[str, Any]:
        """Inspect a private source under the active privacy policy."""
        return active.inspect_private_source(
            resource_id,
            sample_rows=sample_rows,
            distinct_columns=distinct_columns,
            distinct_limit=distinct_limit,
        )

    @server.tool()
    def configure_join_mapping(
        left_resource_id: str,
        left_column: str,
        right_resource_id: str,
        right_column: str,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Store an explicit reviewed join mapping between private/public resources."""
        return active.configure_join_mapping(
            left_resource_id=left_resource_id,
            left_column=left_column,
            right_resource_id=right_resource_id,
            right_column=right_column,
            notes=notes,
        )

    @server.tool()
    def list_join_mappings() -> dict[str, Any]:
        """List reviewed join mappings."""
        return active.list_join_mappings()

    @server.tool()
    def suggest_join_mappings(
        resource_ids: list[str],
        max_suggestions: int = 20,
    ) -> dict[str, Any]:
        """Suggest compatible private/public join keys; each suggestion requires explicit review."""
        return active.suggest_join_mappings(resource_ids, max_suggestions=max_suggestions)

    @server.tool()
    def search_all_resources(
        question: str,
        public_top_k: int = 20,
        public_max_resources: int = 10,
        private_max_resources: int = 10,
        ready_only: bool = True,
    ) -> dict[str, Any]:
        """Search public and private catalogs and include reviewed join mappings."""
        return active.search_all_resources(
            question,
            public_top_k=public_top_k,
            public_max_resources=public_max_resources,
            private_max_resources=private_max_resources,
            ready_only=ready_only,
        )

    @server.tool()
    def get_combined_context_bundle(
        question: str,
        public_resource_ids: list[str] | None = None,
        private_resource_ids: list[str] | None = None,
        public_top_k: int = 20,
        max_resources_each: int = 10,
    ) -> dict[str, Any]:
        """Return private/public profiles, sources, privacy rules, and reviewed joins."""
        return active.get_combined_context_bundle(
            question,
            public_resource_ids=public_resource_ids,
            private_resource_ids=private_resource_ids,
            public_top_k=public_top_k,
            max_resources_each=max_resources_each,
        )

    @server.tool()
    def remove_private_source(resource_id: str) -> dict[str, Any]:
        """Remove one normalized private source, profile, mappings, and registry entries."""
        return active.remove_private_source(resource_id)

    @server.tool()
    def search_resources(
        question: str,
        top_k: int = 20,
        max_resources: int = 10,
        publisher: str | None = None,
        format: str | None = None,
        source_system: str | None = None,
        ready_only: bool = True,
    ) -> dict[str, Any]:
        """Search the complete local Swiss open-data profile catalog."""
        return active.search_resources(
            question,
            top_k=top_k,
            max_resources=max_resources,
            publisher=publisher,
            format=format,
            source_system=source_system,
            ready_only=ready_only,
        )

    @server.tool()
    def get_resource_profile(resource_id: str) -> dict[str, Any]:
        """Return one complete local planning profile."""
        return active.get_resource_profile(resource_id)

    @server.tool()
    def get_context_bundle(
        question: str,
        resource_ids: list[str] | None = None,
        top_k: int = 20,
        max_resources: int = 10,
    ) -> dict[str, Any]:
        """Return deterministic data-planning context for the MCP client."""
        return active.get_context_bundle(
            question,
            resource_ids=resource_ids,
            top_k=top_k,
            max_resources=max_resources,
        )

    @server.tool()
    def materialize_resource(
        resource_id: str,
        scope: dict[str, list[str]] | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Download a scoped PXWeb cube into the local Parquet cache."""
        return active.materialize_resource(resource_id, scope=scope, force=force)

    @server.tool()
    def inspect_source(
        source_handle: str,
        sample_rows: int = 5,
        distinct_columns: list[str] | None = None,
        distinct_limit: int = 20,
    ) -> dict[str, Any]:
        """Inspect a live source schema, sample rows, and selected values."""
        return active.inspect_source(
            source_handle,
            sample_rows=sample_rows,
            distinct_columns=distinct_columns,
            distinct_limit=distinct_limit,
        )

    @server.tool()
    def validate_sql(sql: str, source_handles: list[str]) -> dict[str, Any]:
        """Validate one read-only DuckDB query against explicit sources."""
        return active.validate_sql(sql, source_handles=source_handles)

    @server.tool()
    def execute_sql(
        sql: str,
        source_handles: list[str],
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Execute one validated read-only DuckDB query."""
        return active.execute_sql(sql, source_handles=source_handles, limit=limit)

    @server.tool()
    def run_regression(
        sql: str,
        source_handles: list[str],
        formula: str,
        model: str = "ols",
        covariance: str = "HC3",
    ) -> dict[str, Any]:
        """Fit a deterministic statsmodels OLS or logistic regression."""
        return active.run_regression(
            sql,
            source_handles=source_handles,
            formula=formula,
            model=model,
            covariance=covariance,
        )

    @server.tool()
    def run_statistical_test(
        sql: str,
        source_handles: list[str],
        test: str,
        column_x: str,
        column_y: str,
    ) -> dict[str, Any]:
        """Run Pearson, Spearman, Welch t-test, or chi-square."""
        return active.run_statistical_test(
            sql,
            source_handles=source_handles,
            test=test,
            column_x=column_x,
            column_y=column_y,
        )

    @server.tool()
    def search_literature(
        query: str,
        max_results: int = 12,
        publication_year_from: int | None = None,
        open_access_only: bool = False,
    ) -> dict[str, Any]:
        """Search OpenAlex and return bibliographic evidence without LLM synthesis."""
        return active.search_literature(
            query,
            max_results=max_results,
            publication_year_from=publication_year_from,
            open_access_only=open_access_only,
        )

    @server.tool()
    def create_scientific_report(
        title: str,
        research_question: str,
        sections: list[dict[str, str]],
        source_handles: list[str],
        sql_blocks: list[dict[str, str]] | None = None,
        literature: list[dict[str, Any]] | None = None,
        analyses: list[dict[str, Any]] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        """Create a local reproducible Markdown report from client-authored sections."""
        return active.create_scientific_report(
            title=title,
            research_question=research_question,
            sections=sections,
            source_handles=source_handles,
            sql_blocks=sql_blocks,
            literature=literature,
            analyses=analyses,
            filename=filename,
        )

    @server.tool()
    def format_reproduction_bundle(
        question: str,
        sql: str,
        source_handles: list[str],
        rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Format exact sources and SQL for reproduction."""
        return active.format_reproduction_bundle(
            question=question,
            sql=sql,
            source_handles=source_handles,
            rows=rows,
        )

    return server


def run_server() -> None:
    create_server().run(transport="stdio")
