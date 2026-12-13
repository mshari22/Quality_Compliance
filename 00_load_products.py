from contextlib import closing
from importlib import import_module

import pyodbc
from colorama import Fore, init as colorama_init

warehouse = import_module("05_rule_engine")


def get_connection():
    return pyodbc.connect(warehouse.CONNECTION_STRING)


def main():
    colorama_init(autoreset=True)
    products = warehouse.read_products()
    rows = [
        (int(pid), name, category, origin, float(watts), energy)
        for pid, name, category, origin, watts, energy in products.itertuples(index=False, name=None)
    ]
    print(f"[PRODUCTS] Loading {len(rows):,} products into {warehouse.SQL_DATABASE}")
    with closing(get_connection()) as conn, conn, closing(conn.cursor()) as cursor:
        cursor.execute("""
            CREATE TABLE #TempProducts (
                ProductID INT NOT NULL PRIMARY KEY,
                ProductName NVARCHAR(200) NOT NULL,
                Category NVARCHAR(100) NOT NULL,
                OriginCountry NVARCHAR(100) NOT NULL,
                RatedWattage DECIMAL(10, 2) NOT NULL,
                EnergyClass NVARCHAR(10) NOT NULL
            )
        """)
        # Local temp tables are not visible to all ODBC parameter metadata queries.
        cursor.setinputsizes([
            (pyodbc.SQL_INTEGER, 0, 0), (pyodbc.SQL_WVARCHAR, 200, 0),
            (pyodbc.SQL_WVARCHAR, 100, 0), (pyodbc.SQL_WVARCHAR, 100, 0),
            (pyodbc.SQL_DOUBLE, 0, 0), (pyodbc.SQL_WVARCHAR, 10, 0),
        ])
        cursor.fast_executemany = True
        cursor.executemany(
            "INSERT INTO #TempProducts "
            "(ProductID, ProductName, Category, OriginCountry, RatedWattage, EnergyClass) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        cursor.execute("""
            MERGE dim.DimProducts WITH (HOLDLOCK) AS target
            USING #TempProducts AS source ON target.ProductID = source.ProductID
            WHEN MATCHED THEN UPDATE SET
                ProductName = source.ProductName,
                Category = source.Category,
                OriginCountry = source.OriginCountry,
                RatedWattage = source.RatedWattage,
                EnergyClass = source.EnergyClass
            WHEN NOT MATCHED THEN
                INSERT (ProductID, ProductName, Category, OriginCountry, RatedWattage, EnergyClass)
                VALUES (source.ProductID, source.ProductName, source.Category,
                        source.OriginCountry, source.RatedWattage, source.EnergyClass);
        """)
    print(f"{Fore.GREEN}[SUCCESS] {len(rows):,} products loaded into dim.DimProducts.")


if __name__ == "__main__":
    main()
