"""
Quality & Compliance Data Warehouse    Data Shield ETL
========================================================
Reads inspections_raw.csv, validates every row, and routes:
    Valid    fact.FactInspections
    Corrupt  fact.Quarantine_Logs  (row stored as JSON + error message)

Dependencies:  pip install pandas sqlalchemy pyodbc tqdm colorama
"""

import json
import os
import sys
from datetime import datetime

import pandas as pd
from colorama import Fore, Style, init as colorama_init
from sqlalchemy import create_engine, text
from tqdm import tqdm

# ---------------------------------------------------------------------------
#   CONNECTION CONFIG    Localhost / Windows Authentication
# ---------------------------------------------------------------------------
# Using Windows Auth (Trusted_Connection)  no password needed on localhost.
# If you use SQL Server Express, change to: "localhost\\SQLEXPRESS"
SQL_SERVER      = r"(localdb)\MeshariServer"
SQL_DATABASE    = "Quality_Compliance_DW"
SQL_DRIVER      = "ODBC Driver 17 for SQL Server"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSPECTIONS_CSV = os.path.join(BASE_DIR, "data", "inspections_raw.csv")
SOURCE_FILE_LABEL = "inspections_raw.csv"

# ---------------------------------------------------------------------------
# Validation thresholds
# ---------------------------------------------------------------------------
MAX_WATTAGE = 5000          # MeasuredWattage above this  corrupted
FUTURE_CUTOFF = datetime.now()   # InspectionDate beyond today  corrupted

colorama_init(autoreset=True)


# ===================================================================
# 1.  VALIDATION ENGINE
# ===================================================================
def validate_row(row: pd.Series) -> tuple[bool, str]:
    """
    Return (is_valid, error_message).
    A row is CORRUPTED if ANY of the following rules fire:
       MeasuredWattage > 5 000
       InspectionDate is in the future
       Result is empty / NaN
    """
    errors: list[str] = []

    # Rule 1  Impossible wattage
    try:
        wattage = float(row["MeasuredWattage"])
        if wattage > MAX_WATTAGE:
            errors.append(f"MeasuredWattage ({wattage}) exceeds {MAX_WATTAGE} W")
    except (ValueError, TypeError):
        errors.append(f"MeasuredWattage is not a valid number: {row['MeasuredWattage']}")

    # Rule 2  Future inspection date
    try:
        insp_date = pd.to_datetime(row["InspectionDate"])
        if insp_date > FUTURE_CUTOFF:
            errors.append(f"InspectionDate ({row['InspectionDate']}) is in the future")
    except Exception:
        errors.append(f"InspectionDate is invalid: {row['InspectionDate']}")

    # Rule 3  Missing Result
    if pd.isna(row.get("Result")) or str(row.get("Result", "")).strip() == "":
        errors.append("Result field is empty or missing")

    if errors:
        return False, " | ".join(errors)
    return True, ""


# ===================================================================
# 2.  DATABASE HELPERS
# ===================================================================
def get_engine():
    """Build a SQLAlchemy engine for SQL Server (LocalDB-safe)."""
    import pyodbc
    # LocalDB names contain parentheses/backslashes that break URL parsing,
    # so we pass a raw pyodbc connection string via the creator parameter.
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


def insert_valid_rows(engine, valid_df: pd.DataFrame, city_map: dict[str, int]) -> int:
    """Bulk-insert valid inspection rows into fact.FactInspections."""
    if valid_df.empty:
        return 0
    rows = [
        (
            int(r["InspectionID"]),
            int(r["ProductID"]),
            int(pd.to_datetime(r["InspectionDate"]).strftime('%Y%m%d')),
            float(r["MeasuredWattage"]),
            city_map.get(str(r["City"]).strip(), -1),
            str(r["Result"]).strip(),
        )
        for _, r in valid_df.iterrows()
    ]
    with engine.begin() as conn:
        cur = conn.connection.cursor()
        cur.fast_executemany = True
        cur.executemany(
            "INSERT INTO fact.FactInspections "
            "(InspectionID, ProductID, DateID, MeasuredWattage, CityID, Result) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
    return len(rows)


def insert_quarantine_rows(engine, quarantine_records: list[dict]) -> int:
    """Insert corrupted rows into fact.Quarantine_Logs."""
    if not quarantine_records:
        return 0
    rows = [
        (rec["RawData"], rec["ErrorMessage"], rec["SourceFile"])
        for rec in quarantine_records
    ]
    with engine.begin() as conn:
        cur = conn.connection.cursor()
        cur.fast_executemany = True
        cur.executemany(
            "INSERT INTO fact.Quarantine_Logs (RawData, ErrorMessage, SourceFile) "
            "VALUES (?, ?, ?)",
            rows,
        )
    return len(rows)


def insert_quarantine_alert(engine, n_quarantined: int, total_records: int) -> None:
    """Insert a summary alert if corrupted records were found."""
    if n_quarantined == 0 or total_records == 0:
        return
    
    rate = (n_quarantined / total_records) * 100
    msg = f"Data Shield Alert: {n_quarantined} out of {total_records} records failed validation."
    
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO fact.Quarantine_Alerts (FailedRecords, TotalRecords, QuarantineRate, AlertMessage) "
                 "VALUES (:f, :t, :r, :m)"),
            {"f": n_quarantined, "t": total_records, "r": rate, "m": msg}
        )


# ===================================================================
# 3.  MAIN PIPELINE
# ===================================================================
def main() -> None:
    # --- Banner --------------------------------------------------------
    print()
    print(f"{Fore.CYAN}{'=' * 60}")
    print(f"  [DATA SHIELD ETL]    Quality & Compliance DW")
    print(f"{'=' * 60}{Style.RESET_ALL}")
    print()

    # --- Load CSV -------------------------------------------------------
    if not os.path.isfile(INSPECTIONS_CSV):
        print(f"{Fore.RED}  File not found: {INSPECTIONS_CSV}{Style.RESET_ALL}")
        sys.exit(1)

    df = pd.read_csv(INSPECTIONS_CSV)
    df.columns = df.columns.str.strip()
    total = len(df)
    print(f"  [FILE]  Loaded {Fore.YELLOW}{total:,}{Style.RESET_ALL} rows from {SOURCE_FILE_LABEL}")

    # --- Auto-Classification from dim.ComplianceRules -------------------
    import pyodbc as _pyodbc
    _raw = (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"Trusted_Connection=yes;"
    )
    _eng = create_engine(
        "mssql+pyodbc://",
        creator=lambda: _pyodbc.connect(_raw),
        fast_executemany=True,
    )
    try:
        with _eng.connect() as _conn:
            _rows = _conn.execute(
                text("SELECT Category, RatedWattage_W, LowerBound_W, UpperBound_W "
                     "FROM dim.ComplianceRules")
            ).fetchall()
        rules_df = pd.DataFrame(
            _rows, columns=["Category", "RatedWattage_W", "LowerBound_W", "UpperBound_W"]
        )
        products_df = pd.read_csv(
            os.path.join(BASE_DIR, "data", "products_tech.csv")
        )
        products_df.columns = products_df.columns.str.strip()
        # Attach Category to each inspection row
        df = df.merge(products_df[["ProductID", "Category"]], on="ProductID", how="left")
        # Attach rules per category
        df = df.merge(rules_df, on="Category", how="left")
        # Auto-assign ComplianceStatus (vectorised)
        import numpy as _np
        in_range = df["MeasuredWattage"].between(df["LowerBound_W"], df["UpperBound_W"])
        df["ComplianceStatus"] = _np.where(
            df["RatedWattage_W"].isna(), "Unknown",
            _np.where(in_range, "Compliant", "Non-Compliant")
        )
        n_compliant     = (df["ComplianceStatus"] == "Compliant").sum()
        n_noncompliant  = (df["ComplianceStatus"] == "Non-Compliant").sum()
        print(f"  [AUTO-CLASSIFY]  Compliant: {Fore.GREEN}{n_compliant:,}{Style.RESET_ALL}  "
              f"Non-Compliant: {Fore.RED}{n_noncompliant:,}{Style.RESET_ALL}  "
              f"(rules from dim.ComplianceRules)")
    except Exception as _e:
        df["ComplianceStatus"] = "Unknown"
        print(f"  [AUTO-CLASSIFY]  dim.ComplianceRules unavailable ({_e.__class__.__name__}). "
              f"ComplianceStatus set to Unknown.")
    print()

    # --- Validate -------------------------------------------------------
    valid_rows: list[dict] = []
    quarantine_rows: list[dict] = []

    for _, row in tqdm(df.iterrows(), total=total, desc="    Validating", ncols=70):
        is_valid, error_msg = validate_row(row)

        if is_valid:
            valid_rows.append(
                {
                    "InspectionID":      int(row["InspectionID"]),
                    "ProductID":         int(row["ProductID"]),
                    "InspectionDate":    row["InspectionDate"],
                    "MeasuredWattage":   float(row["MeasuredWattage"]),
                    "City":              row["City"],
                    "Result":            row["Result"],
                    "ComplianceStatus":  row.get("ComplianceStatus", "Unknown"),
                }
            )
        else:
            quarantine_rows.append(
                {
                    "RawData":      json.dumps(row.to_dict(), default=str),
                    "ErrorMessage": error_msg,
                    "SourceFile":   SOURCE_FILE_LABEL,
                }
            )

    n_valid = len(valid_rows)
    n_quarantined = len(quarantine_rows)

    # --- Database Load ----------------------------------------------------
    print(f"  [DB_CONN]  Connecting to SQL Server at {Fore.CYAN}{SQL_SERVER}{Style.RESET_ALL} ")

    import pyodbc
    # LocalDB names contain parentheses/backslashes that break URL parsing,
    # so we pass a raw pyodbc connection string via the creator parameter.
    raw_conn_str = (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"Trusted_Connection=yes;"
    )
    engine = create_engine(
        "mssql+pyodbc://",
        creator=lambda: pyodbc.connect(raw_conn_str),
        fast_executemany=True,
    )

    # Fetch city map for ID lookups and truncate old data
    with engine.begin() as conn:
        # Clear out old fact data for a fresh ETL run
        conn.execute(text("TRUNCATE TABLE fact.FactInspections"))
        conn.execute(text("TRUNCATE TABLE fact.Quarantine_Logs"))
        conn.execute(text("TRUNCATE TABLE fact.Quarantine_Alerts"))
        
        result = conn.execute(text("SELECT CityName, CityID FROM dim.DimCity"))
        city_map = {row[0]: row[1] for row in result.fetchall()}

    with tqdm(total=3, desc="  [LOADING_DB]", ncols=70) as pbar:
        valid_df = pd.DataFrame(valid_rows)
        insert_valid_rows(engine, valid_df, city_map)
        pbar.update(1)

        insert_quarantine_rows(engine, quarantine_rows)
        pbar.update(1)

        insert_quarantine_alert(engine, n_quarantined, total)
        pbar.update(1)

    # --- Summary --------------------------------------------------------
    print()
    print(f"{Fore.CYAN}{'' * 60}{Style.RESET_ALL}")
    print(f"  [ETL SUMMARY]  {Fore.WHITE}{Style.BRIGHT}ETL SUMMARY{Style.RESET_ALL}")
    print(f"{Fore.CYAN}{'' * 60}{Style.RESET_ALL}")
    print(f"       Total rows processed   : {Fore.WHITE}{total:,}{Style.RESET_ALL}")
    print(f"  [SUCCESS]  {n_valid:,} valid rows loaded into fact.FactInspections{Style.RESET_ALL}")
    print(f"  [WARNING]  {n_quarantined:,} rows quarantined into fact.Quarantine_Logs{Style.RESET_ALL}")
    print(f"{Fore.CYAN}{'' * 60}{Style.RESET_ALL}")

    if n_quarantined > 0:
        print()
        print(f"  {Fore.YELLOW}[WARNING] Sample corrupted records:{Style.RESET_ALL}")
        for i, rec in enumerate(quarantine_rows[:5], start=1):
            print(f"     {i}. {Fore.RED}{rec['ErrorMessage']}{Style.RESET_ALL}")
        if n_quarantined > 5:
            print(f"      and {n_quarantined - 5} more")

    print()
    print(f"  {Fore.GREEN}{Style.BRIGHT}  Data Shield ETL complete!{Style.RESET_ALL}")
    print()


if __name__ == "__main__":
    main()
