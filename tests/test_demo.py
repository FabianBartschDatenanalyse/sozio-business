from __future__ import annotations

from pathlib import Path

import pytest

from sozio_business.catalog import Catalog
from sozio_business.privacy import PrivacyPolicy
from sozio_business.private_data import PrivateDataCatalog
from sozio_business.sources import SourceRegistry
from sozio_business.tools import SozioBusinessTools


def test_alpenmarkt_demo_generates_imports_and_joins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = tmp_path / "state"
    monkeypatch.setenv("SOZIO_BUSINESS_STATE_DIR", str(state))
    tools = SozioBusinessTools(
        catalog=Catalog(),
        registry=SourceRegistry(path=state / "sources.json"),
        private_catalog=PrivateDataCatalog(path=state / "private" / "catalog.sqlite"),
        privacy=PrivacyPolicy("protected"),
    )

    result = tools.setup_demo_company()

    assert result["status"] == "ready"
    assert result["manifest"]["company"] == "AlpenMarkt AG"
    assert result["manifest"]["synthetic"] is True
    assert result["manifest"]["rows"]["stores"] == 35
    assert result["manifest"]["rows"]["sales_daily"] == 127925
    assert tools.private_catalog.status()["resource_count"] == 5
    assert tools.private_catalog.status()["join_mapping_count"] == 5
    stores = tools.get_private_source_profile("private:alpenmarkt:stores")
    assert stores["profile"]["sensitive_columns"] == ["manager_email"]
    assert stores["source"]["source_handle"].startswith("source:private_alpenmarkt_stores")
