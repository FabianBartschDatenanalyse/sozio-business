from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from sozio_business.catalog import state_dir

SEED = 20260629
PUBLIC_POPULATION_RESOURCE = (
    "ckan:standige-wohnbevolkerung-der-thurgauer-gemeinden:"
    "30c18f1c-3343-4204-be84-1268a01887c4"
)
MUNICIPALITIES = [
    (4401, "Arbon"),
    (4406, "Dozwil"),
    (4411, "Egnach"),
    (4416, "Hefenhofen"),
    (4421, "Horn"),
    (4426, "Kesswil"),
    (4431, "Roggwil"),
    (4436, "Romanshorn"),
    (4441, "Salmsach"),
    (4446, "Sommeri"),
    (4451, "Uttwil"),
    (4461, "Amriswil"),
    (4471, "Bischofszell"),
    (4476, "Erlen"),
    (4486, "Hauptwil-Gottshaus"),
    (4495, "Hohentannen"),
    (4501, "Kradolf-Schönenberg"),
    (4506, "Sulgen"),
    (4511, "Zihlschlacht-Sitterdorf"),
    (4536, "Basadingen-Schlattingen"),
    (4545, "Diessenhofen"),
    (4546, "Schlatt"),
    (4551, "Aadorf"),
    (4561, "Felben-Wellhausen"),
    (4566, "Frauenfeld"),
    (4571, "Gachnang"),
    (4590, "Hüttlingen"),
    (4591, "Matzingen"),
    (4601, "Neunforn"),
    (4606, "Stettfurt"),
    (4611, "Thundorf"),
    (4616, "Uesslingen-Buch"),
    (4621, "Warth-Weiningen"),
    (4641, "Altnau"),
    (4643, "Bottighofen"),
]
PRODUCT_GROUPS = ["Frische", "Getränke", "Haushalt", "Grundnahrung", "Convenience"]


def generate_alpenmarkt_demo(
    output_dir: Path | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    output = (output_dir or state_dir() / "demo" / "alpenmarkt").resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if manifest_path.exists() and not force:
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    rng = np.random.default_rng(SEED)
    stores = _stores(rng)
    sales = _sales(rng, stores)
    employees = _employees(rng, stores, sales)
    campaigns = _campaigns(rng, stores)
    energy = _energy(rng, stores)

    stores_path = output / "stores.xlsx"
    sales_path = output / "sales_daily.csv"
    employees_path = output / "employees_monthly.parquet"
    campaigns_path = output / "campaigns.json"
    energy_path = output / "energy_monthly.sqlite"
    stores.to_excel(stores_path, index=False)
    sales.to_csv(sales_path, index=False)
    _write_parquet(employees, employees_path)
    campaigns.to_json(campaigns_path, orient="records", force_ascii=False, indent=2)
    _write_sqlite(energy, energy_path, "energy_monthly")

    manifest = {
        "company": "AlpenMarkt AG",
        "synthetic": True,
        "seed": SEED,
        "created_at": datetime.now(UTC).isoformat(),
        "directory": str(output),
        "files": {
            "stores": str(stores_path),
            "sales_daily": str(sales_path),
            "employees_monthly": str(employees_path),
            "campaigns": str(campaigns_path),
            "energy_monthly": str(energy_path),
        },
        "rows": {
            "stores": len(stores),
            "sales_daily": len(sales),
            "employees_monthly": len(employees),
            "campaigns": len(campaigns),
            "energy_monthly": len(energy),
        },
        "public_join": {
            "private_resource": "private:alpenmarkt:stores",
            "private_column": "bfs_gemeindenummer",
            "public_resource": PUBLIC_POPULATION_RESOURCE,
            "public_column": "bfs_nr_gemeinde",
        },
        "known_data_generating_process": {
            "sales": [
                "Higher municipality potential and larger sales area increase revenue.",
                "Weekends, December, discounts, campaigns, and product groups affect revenue.",
                "Random noise remains, so fitted coefficients are not exact identities.",
            ],
            "energy": [
                "Larger stores consume more electricity.",
                "Winter and summer months add seasonal energy use.",
            ],
        },
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def import_alpenmarkt_demo(tools: Any, *, force: bool = False) -> dict[str, Any]:
    manifest = generate_alpenmarkt_demo(force=force)
    specifications = [
        ("stores", "AlpenMarkt Filialen", "private:alpenmarkt:stores", None, ["manager_email"]),
        ("sales_daily", "AlpenMarkt Tagesumsätze", "private:alpenmarkt:sales_daily", None, []),
        ("employees_monthly", "AlpenMarkt Personalmonate", "private:alpenmarkt:employees_monthly", None, []),
        ("campaigns", "AlpenMarkt Kampagnen", "private:alpenmarkt:campaigns", None, []),
        ("energy_monthly", "AlpenMarkt Energiemonate", "private:alpenmarkt:energy_monthly", "energy_monthly", []),
    ]
    imported = []
    existing = {profile["resource_id"] for profile in tools.private_catalog.list()}
    for key, title, resource_id, table_name, sensitive in specifications:
        if resource_id in existing and not force:
            profile = tools.private_catalog.profile(resource_id)
            record = tools.private_catalog.register(resource_id, tools.registry)
            imported.append({"status": "already_imported", "profile": profile, "source": record.source_handle})
            continue
        imported.append(
            tools.import_private_source(
                manifest["files"][key],
                title=title,
                resource_id=resource_id,
                table_name=table_name,
                sensitive_columns=sensitive,
                replace=force,
            )
        )

    mappings = [
        ("private:alpenmarkt:stores", "store_id", "private:alpenmarkt:sales_daily", "store_id"),
        ("private:alpenmarkt:stores", "store_id", "private:alpenmarkt:employees_monthly", "store_id"),
        ("private:alpenmarkt:stores", "store_id", "private:alpenmarkt:energy_monthly", "store_id"),
        ("private:alpenmarkt:stores", "sales_region", "private:alpenmarkt:campaigns", "sales_region"),
        (
            "private:alpenmarkt:stores",
            "bfs_gemeindenummer",
            PUBLIC_POPULATION_RESOURCE,
            "bfs_nr_gemeinde",
        ),
    ]
    configured = [
        tools.configure_join_mapping(
            left_resource_id=left_resource,
            left_column=left_column,
            right_resource_id=right_resource,
            right_column=right_column,
            notes="Synthetic AlpenMarkt demonstration mapping",
        )
        for left_resource, left_column, right_resource, right_column in mappings
    ]
    return {
        "status": "ready",
        "manifest": manifest,
        "resources": imported,
        "join_mappings": configured,
        "recommended_questions": [
            "Welche Filialen erzielen den höchsten Umsatz pro Einwohner ihrer Gemeinde?",
            "Wie hängen Tagesumsatz, Verkaufsfläche, Rabatt, Wochenende und Kampagnen zusammen?",
            "Welche Filialen haben hohe Personalkosten relativ zum Umsatz?",
            "Welche Gemeinden zeigen hohes Marktpotenzial für eine weitere Filiale?",
        ],
    }


def _stores(rng: np.random.Generator) -> pd.DataFrame:
    rows = []
    formats = np.array(["City", "Standard", "Compact"])
    regions = np.array(["West", "Mitte", "See", "Ost"])
    for index, (bfs_id, municipality) in enumerate(MUNICIPALITIES, start=1):
        sales_area = int(rng.integers(320, 1800))
        municipality_potential = int(rng.integers(2500, 32000))
        opened = pd.Timestamp("2002-01-01") + pd.to_timedelta(int(rng.integers(0, 7600)), unit="D")
        rows.append(
            {
                "store_id": f"AM-{index:03d}",
                "store_name": f"AlpenMarkt {municipality}",
                "bfs_gemeindenummer": bfs_id,
                "gemeinde": municipality,
                "kanton": "TG",
                "sales_region": str(regions[(index - 1) % len(regions)]),
                "store_format": str(rng.choice(formats)),
                "sales_area_m2": sales_area,
                "opening_date": opened.date().isoformat(),
                "parking_spaces": int(max(0, sales_area / 28 + rng.normal(0, 8))),
                "municipality_potential": municipality_potential,
                "manager_email": f"store{index:03d}@example.invalid",
            }
        )
    return pd.DataFrame(rows)


def _sales(rng: np.random.Generator, stores: pd.DataFrame) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    rows = []
    product_effect = {
        "Frische": 1.20,
        "Getränke": 0.88,
        "Haushalt": 0.62,
        "Grundnahrung": 1.05,
        "Convenience": 0.72,
    }
    for store in stores.itertuples(index=False):
        base = 950 + store.sales_area_m2 * 1.7 + store.municipality_potential * 0.055
        for date in dates:
            weekend = int(date.dayofweek >= 5)
            december = int(date.month == 12)
            campaign_active = int((date.dayofyear + int(store.store_id[-3:])) % 43 < 8)
            for product_group in PRODUCT_GROUPS:
                discount = float(np.clip(rng.normal(0.055 + 0.025 * campaign_active, 0.02), 0, 0.22))
                revenue = (
                    base
                    * product_effect[product_group]
                    * (1 + 0.18 * weekend + 0.22 * december + 0.10 * campaign_active + 0.9 * discount)
                    * rng.lognormal(0, 0.10)
                )
                average_price = {
                    "Frische": 5.4,
                    "Getränke": 3.1,
                    "Haushalt": 8.8,
                    "Grundnahrung": 4.2,
                    "Convenience": 6.6,
                }[product_group]
                rows.append(
                    {
                        "date": date.date().isoformat(),
                        "store_id": store.store_id,
                        "product_group": product_group,
                        "net_revenue_chf": round(revenue, 2),
                        "units": int(max(1, revenue / average_price)),
                        "discount_rate": round(discount, 4),
                        "campaign_active": campaign_active,
                        "weekend": weekend,
                    }
                )
    return pd.DataFrame(rows)


def _employees(
    rng: np.random.Generator,
    stores: pd.DataFrame,
    sales: pd.DataFrame,
) -> pd.DataFrame:
    sales_frame = sales.copy()
    sales_frame["month"] = sales_frame["date"].str[:7]
    monthly_sales = sales_frame.groupby(["store_id", "month"], as_index=False)["net_revenue_chf"].sum()
    frame = monthly_sales.merge(stores[["store_id", "sales_area_m2"]], on="store_id")
    frame["fte"] = np.maximum(
        3.0,
        frame["sales_area_m2"] / 115 + frame["net_revenue_chf"] / 185000 + rng.normal(0, 0.7, len(frame)),
    ).round(2)
    frame["personnel_cost_chf"] = (frame["fte"] * rng.normal(7200, 260, len(frame))).round(2)
    frame["absence_days"] = np.maximum(0, rng.poisson(frame["fte"] * 0.35)).astype(int)
    return frame[["month", "store_id", "fte", "personnel_cost_chf", "absence_days"]]


def _campaigns(rng: np.random.Generator, stores: pd.DataFrame) -> pd.DataFrame:
    regions = sorted(stores["sales_region"].unique())
    rows = []
    for index in range(1, 33):
        start = pd.Timestamp("2024-01-01") + pd.to_timedelta(int(rng.integers(0, 700)), unit="D")
        duration = int(rng.integers(5, 22))
        rows.append(
            {
                "campaign_id": f"C-{index:03d}",
                "sales_region": str(rng.choice(regions)),
                "channel": str(rng.choice(["Digital", "Print", "Out-of-home", "Loyalty"])),
                "start_date": start.date().isoformat(),
                "end_date": (start + pd.Timedelta(days=duration)).date().isoformat(),
                "budget_chf": round(float(rng.uniform(4500, 42000)), 2),
                "primary_product_group": str(rng.choice(PRODUCT_GROUPS)),
            }
        )
    return pd.DataFrame(rows)


def _energy(rng: np.random.Generator, stores: pd.DataFrame) -> pd.DataFrame:
    months = pd.period_range("2024-01", "2025-12", freq="M")
    rows = []
    for store in stores.itertuples(index=False):
        for month in months:
            seasonal = 1.18 if month.month in {1, 2, 7, 8, 12} else 1.0
            consumption = (3500 + store.sales_area_m2 * 18.5) * seasonal * rng.lognormal(0, 0.045)
            price = float(rng.uniform(0.19, 0.28))
            rows.append(
                {
                    "month": str(month),
                    "store_id": store.store_id,
                    "electricity_kwh": round(consumption, 2),
                    "electricity_cost_chf": round(consumption * price, 2),
                    "renewable_share": round(float(rng.uniform(0.55, 0.95)), 3),
                }
            )
    return pd.DataFrame(rows)


def _write_parquet(frame: pd.DataFrame, path: Path) -> None:
    connection = duckdb.connect(":memory:")
    try:
        connection.register("frame", frame)
        escaped = path.as_posix().replace("'", "''")
        connection.execute(f"COPY frame TO '{escaped}' (FORMAT PARQUET)")
    finally:
        connection.close()


def _write_sqlite(frame: pd.DataFrame, path: Path, table: str) -> None:
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    try:
        frame.to_sql(table, connection, index=False)
    finally:
        connection.close()
