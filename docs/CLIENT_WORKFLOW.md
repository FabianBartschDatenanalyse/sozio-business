# Client Workflow

The MCP client should execute research as visible, reviewable steps. It should
not search once and immediately produce a conclusion.

## Empirical analysis

1. Reformulate the question into outcome, population, geography, time, and comparison.
2. Call `search_resources` separately for each required empirical concept.
3. Call `get_resource_profile` for plausible resources.
4. Call `inspect_source` and inspect types, grain, codes, missing values, and units.
5. Call `suggest_join_mappings` for selected private/public resources.
6. Review key types, grain, uniqueness, missingness, and expected cardinality,
   then call `configure_join_mapping` to confirm the intended join.
7. For PXWeb, select only required codes with `materialize_resource`.
8. State the planned filters, denominator, aggregation, and join keys.
9. Write SQL, then call `validate_sql`.
10. Review validation or execution errors and revise the plan before retrying.
11. Call `execute_sql`; verify row counts, ranges, and known totals.
12. Use `run_statistical_test` or `run_regression` only with an explicit analysis frame.
13. Interpret statistical and substantive uncertainty in the client.

## Literature context

1. Derive several focused English and German search queries.
2. Call `search_literature` for each concept, mechanism, and counterargument.
3. Check title, abstract, year, venue, DOI, and relevance.
4. Distinguish returned bibliographic evidence from claims verified in full text.
5. Synthesize the literature in the client and preserve citations.

## Output

1. Draft methods, results, limitations, and discussion in the client.
2. Call `create_scientific_report` with client-authored sections and exact analyses.
3. Call `format_reproduction_bundle` with source handles and final SQL.
4. Report inaccessible sources and unresolved validity risks explicitly.

The client must not describe an association as causal without a defensible
identification strategy. Regression adds a model, not causal identification.
