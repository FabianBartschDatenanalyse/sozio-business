from __future__ import annotations

import pytest

from sozio_business.literature import search_literature


@pytest.mark.online
def test_openalex_literature_search() -> None:
    result = search_literature("social inequality Switzerland", max_results=3)

    assert result["provider"] == "openalex"
    assert 1 <= result["result_count"] <= 3
    assert all(paper["title"] for paper in result["papers"])
