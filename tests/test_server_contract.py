from __future__ import annotations

import asyncio
from pathlib import Path

from sozio_business.server import create_server


def test_mcp_exposes_expected_tools_without_answer_question() -> None:
    server = create_server()
    tools = asyncio.run(server.list_tools())
    names = {tool.name for tool in tools}

    assert names == {
        "catalog_status",
        "search_resources",
        "get_resource_profile",
        "get_context_bundle",
        "materialize_resource",
        "inspect_source",
        "validate_sql",
        "execute_sql",
        "run_regression",
        "run_statistical_test",
        "search_literature",
        "create_scientific_report",
        "format_reproduction_bundle",
        "private_data_status",
        "setup_demo_company",
        "import_private_source",
        "list_private_sources",
        "get_private_source_profile",
        "inspect_private_source",
        "configure_join_mapping",
        "list_join_mappings",
        "suggest_join_mappings",
        "search_all_resources",
        "get_combined_context_bundle",
        "remove_private_source",
    }
    assert "answer_question" not in names


def test_runtime_has_no_internal_llm_adapter() -> None:
    source_root = Path(__file__).parents[1] / "src" / "sozio_business"
    runtime = "\n".join(path.read_text(encoding="utf-8") for path in source_root.glob("*.py"))

    assert "LLMAdapter" not in runtime
    assert "openai" not in runtime.casefold()
    assert "anthropic" not in runtime.casefold()
