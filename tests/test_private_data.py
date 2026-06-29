from __future__ import annotations

import json
from pathlib import Path

import pytest

from sozio_business.catalog import Catalog
from sozio_business.privacy import PrivacyPolicy
from sozio_business.private_data import PrivateDataCatalog
from sozio_business.sources import SourceRegistry
from sozio_business.tools import SozioBusinessTools


@pytest.fixture
def protected_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SozioBusinessTools:
    state = tmp_path / "state"
    monkeypatch.setenv("SOZIO_BUSINESS_STATE_DIR", str(state))
    registry = SourceRegistry(path=state / "sources.json")
    private = PrivateDataCatalog(path=state / "private" / "catalog.sqlite")
    return SozioBusinessTools(
        catalog=Catalog(),
        registry=registry,
        private_catalog=private,
        privacy=PrivacyPolicy("protected", minimum_group_size=5, maximum_result_rows=10),
    )


def test_private_import_profile_search_and_remove(
    protected_tools: SozioBusinessTools,
    tmp_path: Path,
) -> None:
    source = tmp_path / "stores.csv"
    source.write_text(
        "store_id,bfs_gemeindenummer,revenue,manager_email\n"
        "A,4401,1000,a@example.invalid\n"
        "B,4421,1500,b@example.invalid\n",
        encoding="utf-8",
    )

    imported = protected_tools.import_private_source(
        str(source),
        title="Private stores",
        resource_id="private:test:stores",
    )

    profile = imported["profile"]
    assert profile["row_count"] == 2
    assert profile["sensitive_columns"] == ["manager_email"]
    assert {"store_id", "bfs_gemeindenummer"} <= set(profile["join_keys"])
    assert "store_id" in profile["key_candidates"]
    assert "manager_email" not in profile["key_candidates"]
    assert all("missing_rate" in column for column in profile["columns"])
    assert {column["name"]: column["sensitivity"] for column in profile["columns"]}[
        "manager_email"
    ] == "sensitive"
    assert Path(profile["parquet_path"]).is_file()
    search = protected_tools.search_all_resources("private stores revenue", private_max_resources=5)
    assert search["private"]["resources"][0]["profile"]["resource_id"] == "private:test:stores"

    removed = protected_tools.remove_private_source("private:test:stores")
    assert removed["status"] == "removed"
    assert protected_tools.private_catalog.status()["resource_count"] == 0
    assert not Path(profile["parquet_path"]).exists()


def test_protected_mode_suppresses_samples_sensitive_columns_and_small_groups(
    protected_tools: SozioBusinessTools,
    tmp_path: Path,
) -> None:
    source = tmp_path / "people.csv"
    source.write_text(
        "department,revenue,employee_email\n"
        "A,100,a@example.invalid\n"
        "A,120,b@example.invalid\n"
        "B,90,c@example.invalid\n",
        encoding="utf-8",
    )
    imported = protected_tools.import_private_source(
        str(source),
        title="Protected observations",
        resource_id="private:test:protected",
    )
    handle = imported["source"]["source_handle"]
    reader = imported["source"]["duckdb_reader"]

    inspection = protected_tools.inspect_source(
        handle,
        sample_rows=3,
        distinct_columns=["department"],
    )
    assert inspection["sample_rows"] == []
    assert inspection["distinct_values"] == {}

    rows = protected_tools.execute_sql(
        f"SELECT department, revenue, employee_email AS contact FROM {reader} ORDER BY department",
        source_handles=[handle],
    )
    assert rows["status"] == "blocked_by_privacy_policy"
    assert rows["blocked_columns"] == ["employee_email"]

    blocked = protected_tools.execute_sql(
        f"SELECT department, COUNT(*) AS n FROM {reader} GROUP BY department",
        source_handles=[handle],
    )
    assert blocked["status"] == "blocked_by_privacy_policy"
    assert blocked["rows"] == []


def test_standard_mode_allows_private_samples(
    protected_tools: SozioBusinessTools,
    tmp_path: Path,
) -> None:
    source = tmp_path / "standard.csv"
    source.write_text("store_id,value\nA,1\nB,2\n", encoding="utf-8")
    imported = protected_tools.import_private_source(
        str(source),
        title="Standard observations",
        resource_id="private:test:standard",
    )
    standard = SozioBusinessTools(
        catalog=protected_tools.catalog,
        registry=protected_tools.registry,
        private_catalog=protected_tools.private_catalog,
        privacy=PrivacyPolicy("standard"),
    )

    inspection = standard.inspect_source(imported["source"]["source_handle"], sample_rows=2)

    assert len(inspection["sample_rows"]) == 2


def test_join_mapping_is_validated_and_stored(
    protected_tools: SozioBusinessTools,
    tmp_path: Path,
) -> None:
    left = tmp_path / "left.csv"
    right = tmp_path / "right.csv"
    left.write_text("store_id,value\nA,1\n", encoding="utf-8")
    right.write_text("store_id,other\nA,2\n", encoding="utf-8")
    protected_tools.import_private_source(
        str(left),
        title="Left",
        resource_id="private:test:left",
    )
    protected_tools.import_private_source(
        str(right),
        title="Right",
        resource_id="private:test:right",
    )

    mapping = protected_tools.configure_join_mapping(
        left_resource_id="private:test:left",
        left_column="store_id",
        right_resource_id="private:test:right",
        right_column="store_id",
        notes="Reviewed test mapping",
    )

    assert mapping["status"] == "configured"
    assert mapping["review_status"] == "confirmed"
    assert protected_tools.list_join_mappings()["count"] == 1
    context = protected_tools.get_combined_context_bundle(
        "Join left and right",
        private_resource_ids=["private:test:left", "private:test:right"],
    )
    assert len(context["private_resources"]) == 2
    assert len(context["join_mappings"]) == 1
    readers = {source["resource_id"]: source for source in context["sources"]}
    join_sql = (
        f"SELECT l.store_id, l.value, r.other FROM "
        f"{readers['private:test:left']['duckdb_reader']} l JOIN "
        f"{readers['private:test:right']['duckdb_reader']} r USING (store_id)"
    )
    joined = protected_tools.execute_sql(
        join_sql,
        source_handles=[
            readers["private:test:left"]["source_handle"],
            readers["private:test:right"]["source_handle"],
        ],
    )
    assert joined["status"] == "succeeded"
    assert joined["rows"] == [{"store_id": "A", "value": 1, "other": 2}]
    with pytest.raises(ValueError, match="Unknown column"):
        protected_tools.configure_join_mapping(
            left_resource_id="private:test:left",
            left_column="missing",
            right_resource_id="private:test:right",
            right_column="store_id",
        )


def test_join_suggestions_require_confirmation_and_actions_are_audited(
    protected_tools: SozioBusinessTools,
    tmp_path: Path,
) -> None:
    stores = tmp_path / "stores.csv"
    population = tmp_path / "population.csv"
    stores.write_text("store_id,bfs_gemeindenummer,date\nA,4401,2025-01-01\n", encoding="utf-8")
    population.write_text("bfs_nr_gemeinde,jahr,population\n4401,2025,1000\n", encoding="utf-8")
    protected_tools.import_private_source(
        str(stores),
        resource_id="private:test:stores",
        title="Stores",
    )
    protected_tools.import_private_source(
        str(population),
        resource_id="private:test:population",
        title="Population",
    )

    suggested = protected_tools.suggest_join_mappings(
        ["private:test:stores", "private:test:population"]
    )

    bfs = [item for item in suggested["suggestions"] if item["semantic_key"] == "bfs_municipality_id"]
    assert bfs
    assert bfs[0]["requires_confirmation"] is True
    assert bfs[0]["review_status"] == "suggested"
    profile = protected_tools.get_private_source_profile("private:test:stores")["profile"]
    assert profile["time_coverage"] == [
        {"column": "date", "time_from": "2025-01-01", "time_to": "2025-01-01"}
    ]

    audit_path = protected_tools.private_catalog.audit_path
    events = [json.loads(line)["event"] for line in audit_path.read_text(encoding="utf-8").splitlines()]
    assert events.count("private_source_imported") == 2
    assert "join_mappings_suggested" in events
