# AlpenMarkt AG: Example Analyses

All company records are synthetic. The public population values come from the
profiled Thurgau open-data resource for the permanent resident population.

## 1. Set up the company

Ask the MCP client:

> Call `setup_demo_company`. Then list the private resources and explain their
> grain, join keys, sensitive fields, and active privacy mode.

The setup creates five private resources and five reviewed mappings. The store
table contains 35 rows; daily sales contain 127,925 rows.

## 2. Verify protected mode

Ask:

> Inspect `private:alpenmarkt:stores` and request five sample rows and distinct
> values for `sales_region`.

In protected mode the schema is returned, but `sample_rows` and
`distinct_values` are empty. A SQL query referencing `manager_email` is blocked
before execution, including when the column is assigned an alias.

## 3. Revenue per resident

Use `get_combined_context_bundle` with:

- `private:alpenmarkt:stores`
- `private:alpenmarkt:sales_daily`
- `ckan:standige-wohnbevolkerung-der-thurgauer-gemeinden:30c18f1c-3343-4204-be84-1268a01887c4`

Insert the exact `duckdb_reader` expressions returned by the context bundle:

```sql
WITH revenue AS (
  SELECT
    store_id,
    SUM(net_revenue_chf) AS annual_revenue_chf
  FROM {{sales_daily_reader}}
  WHERE YEAR(date) = 2025
  GROUP BY store_id
),
population AS (
  SELECT
    CAST(bfs_nr_gemeinde AS BIGINT) AS bfs_id,
    MAX(CAST(anzahl_personen AS DOUBLE)) AS population
  FROM {{public_population_reader}}
  WHERE CAST(jahr AS INTEGER) = 2025
  GROUP BY 1
)
SELECT
  st.store_id,
  st.gemeinde,
  ROUND(r.annual_revenue_chf, 2) AS annual_revenue_chf,
  CAST(p.population AS BIGINT) AS population,
  ROUND(r.annual_revenue_chf / p.population, 2) AS revenue_per_resident
FROM {{stores_reader}} AS st
JOIN revenue AS r USING (store_id)
JOIN population AS p
  ON st.bfs_gemeindenummer = p.bfs_id
ORDER BY revenue_per_resident DESC
```

Measured result for seed `20260629`: all 35 stores join successfully. The five
highest synthetic revenue-per-resident values are:

| Store | Municipality | Revenue CHF | Population | CHF per resident |
|---|---|---:|---:|---:|
| AM-006 | Kesswil | 8,615,699.32 | 997 | 8,641.62 |
| AM-027 | Hüttlingen | 7,681,091.22 | 891 | 8,620.75 |
| AM-002 | Dozwil | 5,835,176.31 | 717 | 8,138.32 |
| AM-016 | Hohentannen | 4,721,098.91 | 669 | 7,056.95 |
| AM-004 | Hefenhofen | 9,183,287.07 | 1,324 | 6,936.02 |

This ratio is descriptive. It does not establish local market share because
customers can cross municipal boundaries.

## 4. Revenue regression

Create the analysis frame:

```sql
SELECT
  s.net_revenue_chf,
  s.discount_rate,
  s.weekend,
  s.campaign_active,
  s.product_group,
  st.sales_area_m2,
  st.municipality_potential
FROM {{sales_daily_reader}} AS s
JOIN {{stores_reader}} AS st USING (store_id)
```

Call `run_regression` with:

```text
model      = ols
covariance = HC3
formula    = net_revenue_chf ~ sales_area_m2
             + municipality_potential
             + discount_rate
             + weekend
             + campaign_active
             + C(product_group)
```

Measured result:

| Term | Estimate |
|---|---:|
| `sales_area_m2` | 1.7412 |
| `municipality_potential` | 0.0566 |
| `discount_rate` | 2,911.3360 |
| `weekend` | 591.9405 |
| `campaign_active` | 327.2250 |

`n = 127,925`, `R² = 0.8675`. These estimates recover the deliberately
simulated associations. They are not causal campaign or discount effects.

## 5. Personnel-cost ratio

```sql
WITH revenue AS (
  SELECT
    store_id,
    STRFTIME(date, '%Y-%m') AS month,
    SUM(net_revenue_chf) AS revenue_chf
  FROM {{sales_daily_reader}}
  GROUP BY 1, 2
)
SELECT
  e.store_id,
  ROUND(SUM(e.personnel_cost_chf) / SUM(r.revenue_chf), 4)
    AS personnel_cost_share
FROM {{employees_monthly_reader}} AS e
JOIN revenue AS r USING (store_id, month)
GROUP BY e.store_id
ORDER BY personnel_cost_share DESC
LIMIT 5
```

Measured highest ratios:

| Store | Personnel-cost share |
|---|---:|
| AM-032 | 0.2030 |
| AM-026 | 0.1893 |
| AM-014 | 0.1857 |
| AM-033 | 0.1845 |
| AM-012 | 0.1812 |

## 6. Scientific report

Ask the client to:

1. review the SQL and statistical specification;
2. describe the synthetic data-generating process;
3. distinguish descriptive from causal claims;
4. add relevant retail-location literature through `search_literature`;
5. call `create_scientific_report`;
6. call `format_reproduction_bundle` with the final SQL and source handles.
