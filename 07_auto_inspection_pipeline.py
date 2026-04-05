"""
Data Shield  -  07_auto_inspection_pipeline.py
================================================
Fully Automated Reactive Inspection Pipeline

Trigger : New rows detected in products_tech.csv
Pipeline:
    1. Detect  - find products with no existing inspection record
    2. Lookup  - fetch compliance rules from dim.ComplianceRules
    3. Validate- compute Compliant / Non-Compliant vs rated wattage +-tolerance
    4. Record  - auto-generate inspection rows, append to inspections_raw.csv
                 and insert into fact.FactInspections

Zero manual entry required.

    python 07_auto_inspection_pipeline.py
"""

import os
import json
import warnings
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

warnings.filterwarnings("ignore", message=".*Unrecognized server version.*")
warnings.filterwarnings("ignore", message=".*pandas only supports SQLAlchemy.*")

# ── Connection ─────────────────────────────────────────────────
SQL_SERVER   = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER   = "ODBC Driver 17 for SQL Server"

BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
PRODUCTS_CSV  = os.path.join(BASE_DIR, "data", "products_tech.csv")
INSP_CSV      = os.path.join(BASE_DIR, "data", "inspections_raw.csv")


# ==============================================================
#  HELPERS
# ==============================================================
def get_engine():
    import pyodbc
    raw = (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"Trusted_Connection=yes;"
    )
    return create_engine(
        "mssql+pyodbc://",
        creator=lambda: pyodbc.connect(raw),
        fast_executemany=True,
    )


def load_rules(engine) -> pd.DataFrame:
    """Fetch compliance rules from dim.ComplianceRules (cast Decimal -> float)."""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT Category, "
                 "CAST(RatedWattage_W AS FLOAT), "
                 "CAST(Tolerance_pct  AS FLOAT), "
                 "CAST(LowerBound_W   AS FLOAT), "
                 "CAST(UpperBound_W   AS FLOAT) "
                 "FROM dim.ComplianceRules")
        ).fetchall()
    return pd.DataFrame(
        rows,
        columns=["Category", "RatedWattage_W", "Tolerance_pct",
                 "LowerBound_W", "UpperBound_W"]
    )


def next_inspection_id(insp_df: pd.DataFrame) -> int:
    """Return the next available InspectionID."""
    if insp_df.empty:
        return 1
    return int(insp_df["InspectionID"].max()) + 1


def classify(measured: float, lower: float, upper: float,
             rated: float | None) -> tuple[str, str]:
    """
    Return (ComplianceStatus, Result).
        ComplianceStatus : Compliant | Non-Compliant | Unknown
        Result           : Pass | Fail
    """
    if rated is None or np.isnan(rated):
        return "Unknown", "Fail"
    if lower <= measured <= upper:
        return "Compliant", "Pass"
    return "Non-Compliant", "Fail"


# ==============================================================
#  CORE PIPELINE
# ==============================================================
def run_pipeline() -> pd.DataFrame:
    SEP = "=" * 64
    print(f"\n{SEP}")
    print("  [DATA SHIELD]  Auto Inspection Pipeline  v1.0")
    print(SEP)

    # ── Load source files ──────────────────────────────────────
    products    = pd.read_csv(PRODUCTS_CSV)
    products.columns = products.columns.str.strip()

    inspections = pd.read_csv(INSP_CSV)
    inspections.columns = inspections.columns.str.strip()

    # Normalise InspectionID / ProductID to int
    inspections["InspectionID"] = pd.to_numeric(
        inspections["InspectionID"], errors="coerce").fillna(0).astype(int)
    inspections["ProductID"]    = pd.to_numeric(
        inspections["ProductID"], errors="coerce").fillna(0).astype(int)
    products["ProductID"]       = pd.to_numeric(
        products["ProductID"], errors="coerce").fillna(0).astype(int)

    print(f"\n  Products in CSV      : {len(products):,}")
    print(f"  Existing inspections : {len(inspections):,}")

    # ── Step 1: DETECT new products (no inspection record yet) ──
    inspected_ids = set(inspections["ProductID"].unique())
    new_products  = products[~products["ProductID"].isin(inspected_ids)].copy()

    if new_products.empty:
        print("\n  [INFO]  No new products detected. Pipeline complete.\n")
        return pd.DataFrame()

    print(f"\n  [DETECT] {len(new_products)} new product(s) found:")
    for _, r in new_products.iterrows():
        print(f"    -> ProductID={r['ProductID']}  "
              f"Category={r['Category']}  "
              f"RatedWattage={r['RatedWattage']}")

    # ── Step 2: LOOKUP rules from DB ─────────────────────────
    engine = get_engine()
    rules  = load_rules(engine)
    print(f"\n  [LOOKUP] Loaded {len(rules)} rules from dim.ComplianceRules")

    # Merge rules onto new products by Category
    merged = new_products.merge(rules, on="Category", how="left")

    # ── Step 3: VALIDATE / CLASSIFY (vectorised) ─────────────
    now_str = datetime.now().strftime("%Y-%m-%d")
    start_id = next_inspection_id(inspections)

    new_inspection_rows = []
    for i, row in merged.reset_index(drop=True).iterrows():
        measured = float(row["RatedWattage"])   # use product's rated wattage as the measurement proxy
        lower    = row.get("LowerBound_W", np.nan)
        upper    = row.get("UpperBound_W", np.nan)
        rated    = row.get("RatedWattage_W", np.nan)

        compliance, result = classify(
            measured,
            float(lower) if not pd.isna(lower) else np.nan,
            float(upper) if not pd.isna(upper) else np.nan,
            float(rated) if not pd.isna(rated) else None,
        )

        insp_id = start_id + i
        city    = "Riyadh"   # default city for auto-generated inspections

        new_inspection_rows.append({
            "InspectionID"    : insp_id,
            "ProductID"       : int(row["ProductID"]),
            "InspectionDate"  : now_str,
            "MeasuredWattage" : measured,
            "City"            : city,
            "Result"          : result,
            "ComplianceStatus": compliance,
            "RatedWattage_W"  : rated,
            "LowerBound_W"    : lower,
            "UpperBound_W"    : upper,
            "Deviation_pct"   : round(
                ((measured - rated) / rated * 100) if not pd.isna(rated) else np.nan, 2
            ),
            "AutoGenerated"   : True,
            "GeneratedAt"     : datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    new_insp_df = pd.DataFrame(new_inspection_rows)

    # ── Step 4: AUTO-RECORD ───────────────────────────────────
    print(f"\n  [CLASSIFY] Results:")
    print(f"  {'ID':<8} {'ProductID':<12} {'Category':<22} "
          f"{'Measured':>9} {'Min':>8} {'Max':>8} {'Status'}")
    print(f"  {'-'*82}")
    for _, r in new_insp_df.iterrows():
        cat = merged.loc[
            merged["ProductID"] == r["ProductID"], "Category"
        ].values[0] if r["ProductID"] in merged["ProductID"].values else "?"
        print(f"  {int(r['InspectionID']):<8} "
              f"{int(r['ProductID']):<12} "
              f"{str(cat):<22} "
              f"{r['MeasuredWattage']:>9.1f} "
              f"{r['LowerBound_W'] if not pd.isna(r['LowerBound_W']) else '-':>8} "
              f"{r['UpperBound_W'] if not pd.isna(r['UpperBound_W']) else '-':>8} "
              f"  {r['ComplianceStatus']}")

    # -- Append to inspections_raw.csv --
    csv_cols = ["InspectionID", "ProductID", "InspectionDate",
                "MeasuredWattage", "City", "Result"]
    append_df = new_insp_df[csv_cols]
    
    # Ensure file ends with newline before appending
    if os.path.exists(INSP_CSV) and os.path.getsize(INSP_CSV) > 0:
        with open(INSP_CSV, "rb+") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
                
    append_df.to_csv(INSP_CSV, mode="a", header=False, index=False)
    print(f"\n  [SAVED]  {len(append_df)} row(s) appended to inspections_raw.csv")

    # -- Insert into DB --
    try:
        # Get city map
        with engine.connect() as conn:
            city_rows = conn.execute(
                text("SELECT CityName, CityID FROM dim.DimCity")
            ).fetchall()
            city_map = {r[0]: r[1] for r in city_rows}

        valid_for_db = []
        for _, r in new_insp_df.iterrows():
            insp_date = pd.to_datetime(r["InspectionDate"])
            date_id   = int(insp_date.strftime("%Y%m%d"))
            city_id   = city_map.get(r["City"], -1)
            valid_for_db.append((
                int(r["InspectionID"]),
                int(r["ProductID"]),
                date_id,
                float(r["MeasuredWattage"]),
                city_id,
                str(r["Result"]),
            ))

        with engine.begin() as conn:
            cur = conn.connection.cursor()
            cur.fast_executemany = True
            cur.executemany(
                "INSERT INTO fact.FactInspections "
                "(InspectionID, ProductID, DateID, MeasuredWattage, CityID, Result) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                valid_for_db,
            )
        print(f"  [DB]     {len(valid_for_db)} row(s) inserted into fact.FactInspections")
    except Exception as e:
        print(f"  [DB-WARN] DB insert skipped: {e.__class__.__name__}: {e}")

    # -- Save auto-inspection report --
    report_path = os.path.join(BASE_DIR, "data", "auto_inspection_log.csv")
    if os.path.exists(report_path):
        new_insp_df.to_csv(report_path, mode="a", header=False, index=False)
    else:
        new_insp_df.to_csv(report_path, index=False, encoding="utf-8-sig")
    print(f"  [LOG]    Full auto-inspection log -> {report_path}")

    print(f"\n{SEP}")
    print(f"  Pipeline complete. {len(new_insp_df)} inspection(s) auto-generated.")
    print(SEP + "\n")

    return new_insp_df


# ==============================================================
#  ENTRY POINT
# ==============================================================
if __name__ == "__main__":
    run_pipeline()
