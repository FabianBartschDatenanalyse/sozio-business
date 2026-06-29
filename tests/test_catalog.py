from __future__ import annotations

import json
from pathlib import Path

from sozio_business.catalog import Catalog


def test_catalog_contains_full_profile_set() -> None:
    status = Catalog().status()

    assert status["resource_count"] == 22635
    assert status["catalog_version"] == "2026-06-28"


def test_retrieval_goldset_recall_at_20() -> None:
    fixture = Path(__file__).parent / "fixtures" / "retrieval_goldset.json"
    questions = json.loads(fixture.read_text(encoding="utf-8"))
    catalog = Catalog()
    found = 0
    expected_count = 0

    for case in questions:
        hits = catalog.search(case["question"], top_k=20)
        identities = {
            " ".join(
                (
                    str(hit.profile["resource_id"]),
                    str((hit.profile.get("source") or {}).get("landing_page_url") or ""),
                )
            )
            for hit in hits
        }
        expected = set(case["expected"])
        found += sum(any(resource in identity for identity in identities) for resource in expected)
        expected_count += len(expected)

    assert found / expected_count >= 0.90
