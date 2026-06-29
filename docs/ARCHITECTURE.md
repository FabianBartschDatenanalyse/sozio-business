# Architecture

## Boundary

Sozio Business is a local MCP tool server, not an autonomous research agent. The
MCP client supplies all language-model reasoning. The server exposes
deterministic retrieval, data access, computation, and formatting.

```text
Claude / Codex / another MCP client
  - research design
  - resource selection
  - SQL and SQL review
  - statistical model selection
  - interpretation and prose
                 |
                 | MCP over local stdio
                 v
Sozio Business
  - SQLite profile retrieval
  - public source access and local cache
  - DuckDB SQL and joins
  - scipy tests and statsmodels regression
  - OpenAlex bibliographic retrieval
  - Markdown report and reproduction bundle
```

No prompt is sent from Sozio Business to OpenAI, Anthropic, Google, or another
model provider. Consequently, the customer's existing MCP-capable client
controls model choice, authentication, context, and model billing.

## Data flow

1. The client searches the local versioned profile catalog.
2. The client inspects profiles and live source schemas.
3. Sozio Business proposes semantic join keys; the client reviews types, grain,
   and cardinality before explicitly confirming a mapping.
4. PXWeb selections are narrowed and cached as local Parquet when needed.
5. The client writes read-only DuckDB SQL using registered source handles.
6. Sozio Business validates allowed readers and executes the query locally.
7. Optional statistical functions receive an explicit SQL analysis frame.
8. OpenAlex returns bibliographic records; the client assesses and synthesizes them.
9. Reports, reproduction bundles, and private-operation audit events are saved locally.

## Retrieval

The production default is SQLite FTS5 with light German query normalization and
deterministic term-coverage reranking. It has no daemon, container, embedding
provider, or query-time API cost. Vespa is not part of the runtime.

Vespa remains a development alternative. It should only replace the local
engine if a larger representative benchmark demonstrates enough quality gain
to justify the operational and embedding dependencies.

## Catalog updates

End-user catalog releases are immutable SQLite files distributed separately
from source code. `sozio-business install-catalog` verifies SHA-256 and SQLite
integrity, retains the previous catalog, and atomically installs the release.
The maintainer may still use Vespa while producing profiles; customers do not.

## Security constraints

- SQL must be one read-only statement.
- Every external reader URL must belong to a supplied source handle.
- Catalog downloads must use HTTPS unless they are local files.
- Reports, caches, source registry, and statistical computation remain local.
- Public data providers and OpenAlex still receive ordinary HTTP requests.
