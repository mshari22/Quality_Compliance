"""
Quality & Compliance Data Warehouse    Products Loader
========================================================
Reads products_tech.csv and loads all rows into dim.DimProducts.
Run this BEFORE the Data Shield ETL (03_data_shield_etl.py).

Dependencies:  pip install pandas pyodbc sqlalchemy colorama
"""

import os
import sys

import pandas as pd
import pyodbc
from colorama import Fore, Style, init as colorama_init

# ---------------------------------------------------------------------------
#   CONNECTION CONFIG  (same LocalDB as the ETL script)
# ---------------------------------------------------------------------------
SQL_SERVER   = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER   = "ODBC Driver 17 for SQL Server"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
PRODUCTS_CSV = os.path.join(BASE_DIR, "data", "products_tech.csv")

colorama_init(autoreset=True)


def get_connection():
    """Return a raw pyodbc connection to the LocalDB instance."""
    return pyodbc.connect(
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"Trusted_Connection=yes;"
    )


def main():
    print()
    print(f"{Fore.CYAN}{'=' * 60}")
    print(f"  [PRODUCTS LOADER]    dim.DimProducts")
    print(f"{'=' * 60}{Style.RESET_ALL}")
    print()

    # --- Load CSV -----------------------------------------------------------
    if not os.path.isfile(PRODUCTS_CSV):
        print(f"{Fore.RED}  File not found: {PRODUCTS_CSV}{Style.RESET_ALL}")
        sys.exit(1)

    df = pd.read_csv(PRODUCTS_CSV)
    df.columns = df.columns.str.strip()          # remove any leading/trailing spaces
    # Use the new map method instead of the deprecated applymap
    df = df.map(lambda x: x.strip() if isinstance(x, str) else x)
    total = len(df)
    print(f"  [FILE]  Loaded {Fore.YELLOW}{total:,}{Style.RESET_ALL} products from products_tech.csv")

    # --- Connect & insert ---------------------------------------------------
    print(f"  [DB_CONN]  Connecting to {Fore.CYAN}{SQL_SERVER}{Style.RESET_ALL} ...")
    conn = get_connection()
    cursor = conn.cursor()
    cursor.fast_executemany = True

    rows = [
        (
            int(row["ProductID"]),
            str(row["ProductName"]),
            str(row["Category"]),
            str(row["OriginCountry"]),
            float(row["RatedWattage"]),
            str(row["EnergyClass"]),
        )
        for _, row in df.iterrows()
    ]

    # 1. Create a temporary table
    cursor.execute("""
        CREATE TABLE #TempProducts (
            ProductID INT,
            ProductName NVARCHAR(200),
            Category NVARCHAR(100),
            OriginCountry NVARCHAR(100),
            RatedWattage DECIMAL(10, 2),
            EnergyClass NVARCHAR(10)
        )
    """)

    # 2. Insert into the temporary table
    cursor.executemany(
        "INSERT INTO #TempProducts "
        "(ProductID, ProductName, Category, OriginCountry, RatedWattage, EnergyClass) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )

    # 3. MERGE into the real table (Upsert)
    #    Target is dim.DimProducts, Source is #TempProducts
    cursor.execute("""
        MERGE INTO dim.DimProducts AS Target
        USING #TempProducts AS Source
        ON Target.ProductID = Source.ProductID
        WHEN MATCHED THEN
            UPDATE SET 
                Target.ProductName = Source.ProductName,
                Target.Category = Source.Category,
                Target.OriginCountry = Source.OriginCountry,
                Target.RatedWattage = Source.RatedWattage,
                Target.EnergyClass = Source.EnergyClass
        WHEN NOT MATCHED BY TARGET THEN
            INSERT (ProductID, ProductName, Category, OriginCountry, RatedWattage, EnergyClass)
            VALUES (Source.ProductID, Source.ProductName, Source.Category, Source.OriginCountry, Source.RatedWattage, Source.EnergyClass);
    """)
    conn.commit()
    cursor.close()
    conn.close()

    # --- Summary ------------------------------------------------------------
    print()
    print(f"{Fore.CYAN}{'' * 60}{Style.RESET_ALL}")
    print(f"  [SUCCESS]  {total:,} products loaded into dim.DimProducts{Style.RESET_ALL}")
    print(f"{Fore.CYAN}{'' * 60}{Style.RESET_ALL}")
    print()
    print(f"  {Fore.GREEN}{Style.BRIGHT}  You can now run 03_data_shield_etl.py{Style.RESET_ALL}")
    print()


if __name__ == "__main__":
    main()
