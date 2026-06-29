from __future__ import annotations

import os
from dataclasses import asdict
from typing import Any

from sozio_business.sources import SourceRecord

PRIVACY_MODES = {"standard", "protected", "local_only"}
COUNT_COLUMNS = {"count", "n", "row_count", "rows", "anzahl", "fallzahl"}


class PrivacyPolicy:
    def __init__(
        self,
        mode: str | None = None,
        *,
        minimum_group_size: int | None = None,
        maximum_result_rows: int | None = None,
    ) -> None:
        self.mode = (mode or os.environ.get("SOZIO_BUSINESS_PRIVACY_MODE") or "protected").casefold()
        if self.mode not in PRIVACY_MODES:
            raise ValueError(f"privacy mode must be one of {sorted(PRIVACY_MODES)}")
        self.minimum_group_size = minimum_group_size or int(
            os.environ.get("SOZIO_BUSINESS_MINIMUM_GROUP_SIZE", "5")
        )
        self.maximum_result_rows = maximum_result_rows or int(
            os.environ.get("SOZIO_BUSINESS_MAXIMUM_PRIVATE_ROWS", "100")
        )

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "minimum_group_size": self.minimum_group_size,
            "maximum_private_result_rows": self.maximum_result_rows,
            "raw_private_samples_allowed": self.mode == "standard",
            "note": (
                "local_only applies strict output controls but cannot verify that the MCP client uses a local model."
                if self.mode == "local_only"
                else None
            ),
        }

    def protect_inspection(
        self,
        source: SourceRecord,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if not _is_private(source) or self.mode == "standard":
            return result
        protected = {**result}
        protected["sample_rows"] = []
        protected["distinct_values"] = {}
        protected["privacy"] = {
            **self.status(),
            "suppressed": ["sample_rows", "distinct_values"],
        }
        return protected

    def private_limit(self, sources: list[SourceRecord], requested: int | None) -> int | None:
        if not any(_is_private(source) for source in sources) or self.mode == "standard":
            return requested
        return min(requested, self.maximum_result_rows) if requested is not None else self.maximum_result_rows

    def protect_sql_result(
        self,
        sources: list[SourceRecord],
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if not any(_is_private(source) for source in sources) or self.mode == "standard":
            return result
        if result.get("status") != "succeeded":
            return result
        sensitive = {
            str(column).casefold()
            for source in sources
            for column in source.metadata.get("sensitive_columns") or []
            if _is_private(source)
        }
        visible_columns = [
            column for column in result.get("columns") or [] if str(column).casefold() not in sensitive
        ]
        removed = [
            column for column in result.get("columns") or [] if str(column).casefold() in sensitive
        ]
        rows = [
            {column: row.get(column) for column in visible_columns}
            for row in result.get("rows") or []
        ]
        unsafe_counts = []
        for index, row in enumerate(rows):
            for column, value in row.items():
                if str(column).casefold() in COUNT_COLUMNS and isinstance(value, (int, float)):
                    if 0 < value < self.minimum_group_size:
                        unsafe_counts.append({"row": index, "column": column, "value": value})
        if unsafe_counts:
            return {
                "status": "blocked_by_privacy_policy",
                "error": "Result contains groups below the configured minimum group size.",
                "privacy": self.status(),
                "violations": unsafe_counts[:20],
                "rows": [],
                "columns": visible_columns,
                "validation": result.get("validation"),
            }
        return {
            **result,
            "columns": visible_columns,
            "rows": rows,
            "privacy": {
                **self.status(),
                "removed_sensitive_columns": removed,
            },
        }

    def reject_sensitive_analysis(
        self,
        sources: list[SourceRecord],
        referenced_columns: list[str],
    ) -> dict[str, Any] | None:
        if self.mode == "standard":
            return None
        sensitive = {
            str(column).casefold()
            for source in sources
            for column in source.metadata.get("sensitive_columns") or []
            if _is_private(source)
        }
        blocked = sorted({column for column in referenced_columns if column.casefold() in sensitive})
        if not blocked:
            return None
        return {
            "status": "blocked_by_privacy_policy",
            "error": "Sensitive columns cannot be used by this analysis in protected mode.",
            "blocked_columns": blocked,
            "privacy": self.status(),
            "sources": [asdict(source) for source in sources],
        }


def _is_private(source: SourceRecord) -> bool:
    return bool(source.metadata.get("private"))
