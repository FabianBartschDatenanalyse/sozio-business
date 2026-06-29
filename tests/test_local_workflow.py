from __future__ import annotations

from pathlib import Path

import pytest

from sozio_business.reports import create_scientific_report
from sozio_business.sources import SourceRecord, SourceRegistry
from sozio_business.sql import execute_sql, validate_sql
from sozio_business.statistics import run_regression, run_statistical_test


@pytest.fixture
def local_source(tmp_path: Path) -> tuple[SourceRecord, str]:
    csv_path = tmp_path / "observations.csv"
    csv_path.write_text(
        "municipality,year,x,y,group\n"
        "A,2020,1,3,left\n"
        "A,2021,2,5,left\n"
        "B,2020,3,7,right\n"
        "B,2021,4,9,right\n"
        "C,2021,5,11,right\n",
        encoding="utf-8",
    )
    source_url = csv_path.resolve().as_posix()
    record = SourceRecord(
        source_handle="source:test:local",
        resource_id="test-local-data",
        title="Local test observations",
        source_url=source_url,
        duckdb_reader=f"read_csv_auto('{source_url}')",
        format="csv",
        access_method="local_test",
    )
    sql = f"SELECT * FROM read_csv_auto('{source_url}')"
    return record, sql


def test_registry_sql_and_join(local_source: tuple[SourceRecord, str], tmp_path: Path) -> None:
    record, _ = local_source
    registry = SourceRegistry(path=tmp_path / "sources.json")
    registry.records[record.source_handle] = record
    registry.save()
    assert SourceRegistry(path=registry.path).get(record.source_handle) == record
    sql = (
        f"WITH base AS (SELECT * FROM {record.duckdb_reader}), "
        "years AS (SELECT year, COUNT(*) AS n FROM base GROUP BY year) "
        "SELECT b.municipality, b.year, y.n FROM base b JOIN years y USING (year) ORDER BY 1, 2"
    )

    assert validate_sql(sql, [record])["valid"] is True
    result = execute_sql(sql, [record])
    assert result["status"] == "succeeded"
    assert result["row_count"] == 5
    assert result["rows"][0] == {"municipality": "A", "year": 2020, "n": 2}


def test_sql_rejects_empty_and_unregistered_sources(local_source: tuple[SourceRecord, str]) -> None:
    record, _ = local_source

    assert validate_sql("", [record])["issues"][0]["code"] == "sql_missing"
    result = validate_sql("SELECT * FROM read_csv_auto('C:/not-registered.csv')", [record])
    assert result["valid"] is False
    assert any(issue["code"] == "source_not_allowed" for issue in result["issues"])


def test_regression_and_statistical_test(local_source: tuple[SourceRecord, str]) -> None:
    record, sql = local_source

    regression = run_regression(
        sql=sql,
        sources=[record],
        formula="y ~ x",
        model="ols",
        covariance="HC3",
    )
    assert regression["status"] == "succeeded"
    slope = next(item for item in regression["coefficients"] if item["term"] == "x")
    assert slope["estimate"] == pytest.approx(2.0)

    correlation = run_statistical_test(
        sql=sql,
        sources=[record],
        test="pearson",
        column_x="x",
        column_y="y",
    )
    assert correlation["status"] == "succeeded"
    assert correlation["statistic"] == pytest.approx(1.0)


def test_scientific_report_is_written_locally(
    local_source: tuple[SourceRecord, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, sql = local_source
    monkeypatch.setenv("SOZIO_BUSINESS_STATE_DIR", str(tmp_path / "state"))

    result = create_scientific_report(
        title="Lokaler Forschungsbericht",
        research_question="Wie hängen x und y zusammen?",
        sections=[{"heading": "Ergebnis", "content": "Der Zusammenhang ist positiv."}],
        sources=[record],
        sql_blocks=[{"title": "Analyse", "sql": sql}],
        analyses=[{"model": "ols", "estimate": 2.0}],
    )

    output = Path(result["path"])
    assert output.is_file()
    text = output.read_text(encoding="utf-8")
    assert "## Datenquellen" in text
    assert "## Reproduzierbarer SQL-Anhang" in text
    assert record.source_url in text


def test_scientific_report_normalizes_author_formats(
    local_source: tuple[SourceRecord, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, _ = local_source
    monkeypatch.setenv("SOZIO_BUSINESS_STATE_DIR", str(tmp_path / "state"))
    literature = [
        {"authors": "Max Muster", "publication_year": 2024, "title": "String author"},
        {"authors": ["Anna Beispiel", "John Doe"], "publication_year": 2023, "title": "Author list"},
        {
            "authors": [{"display_name": "Maria Musterfrau"}],
            "publication_year": 2022,
            "title": "OpenAlex-like author",
        },
        {
            "authors": [{"author": {"display_name": "Nested Author"}}],
            "publication_year": 2021,
            "title": "Nested OpenAlex author",
        },
        {"authors": None, "publication_year": 2020, "title": "Missing author"},
    ]

    result = create_scientific_report(
        title="Literaturformate",
        research_question="Wer hat die Literatur verfasst?",
        sections=[],
        sources=[record],
        literature=literature,
    )

    markdown = result["markdown"]
    assert "- Max Muster (2024). String author." in markdown
    assert "- Anna Beispiel, John Doe (2023). Author list." in markdown
    assert "- Maria Musterfrau (2022). OpenAlex-like author." in markdown
    assert "- Nested Author (2021). Nested OpenAlex author." in markdown
    assert "- Unknown author (2020). Missing author." in markdown
    assert "M, a, x" not in markdown
