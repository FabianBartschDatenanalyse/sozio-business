# Private Data and Model Boundaries

## What remains local

Sozio Business imports company files into a local state directory, normalizes
them to Parquet, profiles them in SQLite, and executes DuckDB and statistical
computations locally. No internal model provider is called.

## What may reach the MCP client's model

Any tool response visible to Claude, Codex, or another MCP client may be sent to
that client's configured model provider. Local execution alone does not prevent
this. Source schemas, aggregate results, report sections, and errors can all
become model context.

## Protected mode

Protected mode is the default and:

- returns private schemas without raw samples or distinct values;
- blocks SQL, tests, and regressions that reference columns classified as sensitive;
- caps private result rows;
- blocks results containing explicit count columns below the minimum group size;
- blocks tests and regressions that directly reference sensitive columns.

These controls reduce accidental disclosure. They do not detect every possible
inference, differencing attack, unsafe aggregate, or identifier hidden under an
alias.

## Local-only mode

Local-only mode applies the strict protected controls and signals that the MCP
client must use a local model. MCP does not expose a reliable mechanism for the
server to verify where the client sends context. Deployment policy must enforce
the model choice.

## Production requirements

Before real confidential or personal data is used:

1. classify fields and purposes;
2. define retention and deletion rules;
3. use least-privilege filesystem permissions;
4. select an approved model deployment and contractual data policy;
5. add organization-specific disclosure controls;
6. review audit logs and incident procedures;
7. perform legal review for applicable Swiss and international requirements.
