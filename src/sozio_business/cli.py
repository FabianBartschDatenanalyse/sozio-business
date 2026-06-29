from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sozio_business.catalog import Catalog, catalog_path, state_dir
from sozio_business.catalog_updates import install_catalog
from sozio_business.server import run_server
from sozio_business.tools import SozioBusinessTools


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="sozio-business")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("mcp-server")
    commands.add_parser("doctor")
    search = commands.add_parser("search")
    search.add_argument("question")
    search.add_argument("--top-k", type=int, default=10)
    commands.add_parser("catalog-status")
    commands.add_parser("private-status")
    setup_demo = commands.add_parser("setup-demo")
    setup_demo.add_argument("--force", action="store_true")
    import_private = commands.add_parser("import-private")
    import_private.add_argument("path")
    import_private.add_argument("--title")
    import_private.add_argument("--resource-id")
    import_private.add_argument("--table-name")
    import_private.add_argument("--sheet-name")
    import_private.add_argument("--sensitive-column", action="append", default=[])
    import_private.add_argument("--replace", action="store_true")
    update = commands.add_parser("install-catalog")
    update.add_argument("source", help="Local file path or HTTPS URL")
    update.add_argument("--sha256", required=True)
    return root


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    if args.command == "mcp-server":
        run_server()
        return
    if args.command == "install-catalog":
        _print(install_catalog(args.source, sha256=args.sha256))
        return
    if args.command == "private-status":
        _print(SozioBusinessTools().private_data_status())
        return
    if args.command == "setup-demo":
        _print(SozioBusinessTools().setup_demo_company(force=args.force))
        return
    if args.command == "import-private":
        _print(
            SozioBusinessTools().import_private_source(
                args.path,
                title=args.title,
                resource_id=args.resource_id,
                table_name=args.table_name,
                sheet_name=args.sheet_name,
                sensitive_columns=args.sensitive_column,
                replace=args.replace,
            )
        )
        return
    catalog = Catalog()
    if args.command == "doctor":
        _print(
            {
                "status": "ok",
                "catalog": catalog.status(),
                "catalog_path": str(catalog_path()),
                "state_dir": str(state_dir()),
                "search_engine": "sqlite_fts5",
                "internal_llm_calls": False,
                "vespa_required": False,
                "docker_required": False,
                "private_data": SozioBusinessTools().private_data_status(),
            }
        )
        return
    if args.command == "catalog-status":
        _print(catalog.status())
        return
    if args.command == "search":
        _print(
            {
                "question": args.question,
                "hits": [
                    {
                        "score": hit.score,
                        "matched_terms": hit.matched_terms,
                        "resource_id": hit.profile.get("resource_id"),
                        "title": hit.profile.get("title"),
                        "publisher": hit.profile.get("publisher"),
                    }
                    for hit in catalog.search(args.question, top_k=args.top_k)
                ],
            }
        )


def _print(value: Any) -> None:
    json.dump(value, sys.stdout, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write("\n")
