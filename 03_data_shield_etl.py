
import json
import os
import sys
from datetime import datetime

import pandas as pd
from colorama import Fore, Style, init as colorama_init
from sqlalchemy import create_engine, text
from tqdm import tqdm


SQL_SERVER      = r"(localdb)\MeshariServer"
SQL_DATABASE    = "Quality_Compliance_DW"
SQL_DRIVER      = "ODBC Driver 17 for SQL Server"


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSPECTIONS_CSV = os.path.join(BASE_DIR, "data", "inspections_raw.csv")
SOURCE_FILE_LABEL = "inspections_raw.csv"


MAX_WATTAGE = 5000
FUTURE_CUTOFF = datetime.now()

colorama_init(autoreset=True)


def validate_row(row: pd.Series) -> tuple[bool, str]:
    errors: list[str] = []


    try:
        wattage = float(row["MeasuredWattage"])
        if wattage > MAX_WATTAGE:
            errors.append(f"MeasuredWattage ({wattage}) exceeds {MAX_WATTAGE} W")
    except (ValueError, TypeError):
        errors.append(f"MeasuredWattage is not a valid number: {row['MeasuredWattage']}")


    try:
        insp_date = pd.to_datetime(row["InspectionDate"])
        if insp_date > FUTURE_CUTOFF:
            errors.append(f"InspectionDate ({row['InspectionDate']}) is in the future")
    except Exception:
        errors.append(f"InspectionDate is invalid: {row['InspectionDate']}")


    if pd.isna(row.get("Result")) or str(row.get("Result", "")).strip() == "":
        errors.append("Result field is empty or missing")

    if errors:
        return False, " | ".join(errors)
    return True, ""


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


def insert_valid_rows(engine, df_final: pd.DataFrame) -> int:
    if df_final.empty:
        return 0


    rows = [tuple(x) for x in df_final.itertuples(index=False, name=None)]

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


def main() -> None:

    print()
    print(f"{Fore.CYAN}{'=' * 60}")
    print(f"  [DATA SHIELD ETL]    Quality & Compliance DW")
    print(f"{'=' * 60}{Style.RESET_ALL}")
    print()


    if not os.path.isfile(INSPECTIONS_CSV):
        print(f"{Fore.RED}  File not found: {INSPECTIONS_CSV}{Style.RESET_ALL}")
        sys.exit(1)

    df = pd.read_csv(INSPECTIONS_CSV)
    df.columns = df.columns.str.strip()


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
            _res = _conn.execute(text("SELECT InspectionID FROM fact.FactInspections"))
            existing_ids = {row[0] for row in _res.fetchall()}
    except Exception:
        existing_ids = set()

    df = df[~df["InspectionID"].isin(existing_ids)]
    total = len(df)
    if total == 0:
        print(f"  [FILE]  No new records to process. All rows already exist in SQL.")
        print()
        sys.exit(0)

    print(f"  [FILE]  Loaded {Fore.YELLOW}{total:,}{Style.RESET_ALL} NEW rows from {SOURCE_FILE_LABEL}")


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

        df = df.merge(products_df[["ProductID", "Category"]], on="ProductID", how="left")

        df = df.merge(rules_df, on="Category", how="left")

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


    print(f"  [DB_CONN]  Connecting to SQL Server at {Fore.CYAN}{SQL_SERVER}{Style.RESET_ALL} ")

    import pyodbc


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


    with engine.begin() as conn:
        result = conn.execute(text("SELECT CityName, CityID FROM dim.DimCity"))
        city_map = {row[0]: row[1] for row in result.fetchall()}

    with tqdm(total=3, desc="  [LOADING_DB]", ncols=70) as pbar:
        valid_df = pd.DataFrame(valid_rows)

        if not valid_df.empty:
            valid_df['DateID'] = pd.to_datetime(valid_df['InspectionDate']).dt.strftime('%Y%m%d').astype(int)
            valid_df['CityID'] = valid_df['City'].astype(str).str.strip().map(city_map).fillna(-1).astype(int)


            ordered_cols = ['InspectionID', 'ProductID', 'DateID', 'MeasuredWattage', 'CityID', 'Result']
            insert_df = valid_df[ordered_cols].copy()
        else:
            insert_df = pd.DataFrame(columns=['InspectionID', 'ProductID', 'DateID', 'MeasuredWattage', 'CityID', 'Result'])


        try:
            with engine.connect() as _conn:
                sql_cols = list(_conn.execute(text("SELECT TOP 0 * FROM fact.FactInspections")).keys())
                print(f"\nSQL Columns: {sql_cols}")
        except Exception as e:
            print(f"\nSQL Columns: [Error fetching: {e}]")

        print(f"Python DF Columns: {insert_df.columns.tolist()}")
        print()


        insert_valid_rows(engine, insert_df)
        pbar.update(1)

        insert_quarantine_rows(engine, quarantine_rows)
        pbar.update(1)

        insert_quarantine_alert(engine, n_quarantined, total)
        pbar.update(1)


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
