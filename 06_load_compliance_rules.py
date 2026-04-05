"""
Data Shield  -  06_load_compliance_rules.py
============================================
Creates dim.ComplianceRules in SQL Server and loads compliance_rules.csv.
Safe to re-run whenever the rules CSV changes (full replace).

    python 06_load_compliance_rules.py
"""

import os
import pyodbc
import pandas as pd
from sqlalchemy import create_engine, text

# ── Connection ────────────────────────────────────────────────
SQL_SERVER   = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER   = "ODBC Driver 17 for SQL Server"

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
RULES_CSV    = os.path.join(BASE_DIR, "data", "compliance_rules.csv")

CREATE_TABLE_SQL = """
IF NOT EXISTS (
    SELECT * FROM sys.tables
    WHERE SCHEMA_NAME(schema_id) = 'dim' AND name = 'ComplianceRules'
)
BEGIN
    CREATE TABLE dim.ComplianceRules (
        RuleID          INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        Category        NVARCHAR(100)     NOT NULL UNIQUE,
        RatedWattage_W  DECIMAL(10,2)     NOT NULL,
        Tolerance_pct   DECIMAL(5,2)      NOT NULL,
        LowerBound_W    DECIMAL(10,2)     NOT NULL,
        UpperBound_W    DECIMAL(10,2)     NOT NULL,
        UpdatedAt       DATETIME2         NOT NULL DEFAULT GETDATE()
    );
END
"""


def get_engine():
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


def main():
    SEP = "=" * 62
    print(f"\n{SEP}")
    print("  [DATA SHIELD]  Compliance Rules Loader")
    print(SEP)

    # -- Load CSV --
    df = pd.read_csv(RULES_CSV)
    print(f"\n  [FILE]  Loaded {len(df)} rules from compliance_rules.csv")

    # -- Connect & create table if not exists --
    engine = get_engine()
    print(f"  [DB]    Connecting to {SQL_SERVER} ...")

    with engine.begin() as conn:
        conn.execute(text(CREATE_TABLE_SQL))

        # Upsert: insert new categories only, update existing ones (never delete)
        cur = conn.connection.cursor()
        cur.fast_executemany = True
        rows = [
            (
                str(row["Category"]),
                float(row["RatedWattage_W"]),
                float(row["Tolerance_pct"]),
                float(row["LowerBound_W"]),
                float(row["UpperBound_W"]),
            )
            for _, row in df.iterrows()
        ]
        cur.executemany(
            """
            MERGE dim.ComplianceRules AS target
            USING (VALUES (?, ?, ?, ?, ?)) AS source
                  (Category, RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W)
            ON target.Category = source.Category
            WHEN MATCHED THEN
                UPDATE SET
                    RatedWattage_W = source.RatedWattage_W,
                    Tolerance_pct  = source.Tolerance_pct,
                    LowerBound_W   = source.LowerBound_W,
                    UpperBound_W   = source.UpperBound_W,
                    UpdatedAt      = GETDATE()
            WHEN NOT MATCHED THEN
                INSERT (Category, RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W)
                VALUES (source.Category, source.RatedWattage_W, source.Tolerance_pct,
                        source.LowerBound_W, source.UpperBound_W);
            """,
            rows,
        )

        count = conn.execute(
            text("SELECT COUNT(*) FROM dim.ComplianceRules")
        ).scalar()

    print(f"  [OK]    {count} rules loaded into dim.ComplianceRules\n")

    # -- Print rules table --
    print(f"  {'#':<4} {'Category':<22} {'Rated (W)':>10} {'Tol%':>6} {'Min (W)':>9} {'Max (W)':>9}")
    print(f"  {'-'*64}")
    for i, r in df.reset_index().iterrows():
        print(f"  {i+1:<4} {r['Category']:<22} "
              f"{r['RatedWattage_W']:>10.1f} "
              f"{r['Tolerance_pct']:>5.0f}% "
              f"{r['LowerBound_W']:>9.1f} "
              f"{r['UpperBound_W']:>9.1f}")

    print(f"\n{SEP}")
    print("  Compliance rules loaded successfully. Ready for Rule Engine.")
    print(f"{SEP}\n")


if __name__ == "__main__":
    main()
