from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from sozio_business.catalog import Catalog


def main() -> None:
    fixture = Path(__file__).parents[1] / "tests" / "fixtures" / "retrieval_goldset.json"
    questions = json.loads(fixture.read_text(encoding="utf-8"))
    catalog = Catalog()
    cases: list[dict[str, Any]] = []
    found = 0
    expected_count = 0
    durations = []
    for case in questions:
        started = time.perf_counter()
        hits = catalog.search(case["question"], top_k=20)
        duration_ms = (time.perf_counter() - started) * 1000
        durations.append(duration_ms)
        identities = [
            " ".join(
                (
                    str(hit.profile["resource_id"]),
                    str((hit.profile.get("source") or {}).get("landing_page_url") or ""),
                )
            )
            for hit in hits
        ]
        matched = [
            resource
            for resource in case["expected"]
            if any(resource in identity for identity in identities)
        ]
        found += len(matched)
        expected_count += len(case["expected"])
        cases.append(
            {
                "id": case["id"],
                "found": len(matched),
                "expected": len(case["expected"]),
                "matched": matched,
                "duration_ms": round(duration_ms, 2),
            }
        )
    print(
        json.dumps(
            {
                "engine": "sqlite_fts5_local_rerank",
                "questions": len(questions),
                "found": found,
                "expected": expected_count,
                "recall_at_20": round(found / expected_count, 6),
                "mean_query_ms": round(sum(durations) / len(durations), 2),
                "cases": cases,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
