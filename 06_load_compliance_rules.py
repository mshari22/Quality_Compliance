from contextlib import closing
from importlib import import_module

from sqlalchemy import text

warehouse = import_module("05_rule_engine")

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


def main():
    rules = warehouse.read_rules_csv()
    rows = list(rules.itertuples(index=True, name=None))
    print(f"[RULES] Loading {len(rows)} categories into {warehouse.SQL_DATABASE}")
    engine = warehouse.get_engine()
    with engine.begin() as conn:
        conn.execute(text(CREATE_TABLE_SQL))
        with closing(conn.connection.cursor()) as cur:
            cur.fast_executemany = True
            cur.executemany(
                """
                MERGE dim.ComplianceRules WITH (HOLDLOCK) AS target
                USING (VALUES (?, ?, ?, ?, ?)) AS source
                      (Category, RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W)
                ON target.Category = source.Category
                WHEN MATCHED THEN UPDATE SET
                    Category = source.Category,
                    RatedWattage_W = source.RatedWattage_W,
                    Tolerance_pct = source.Tolerance_pct,
                    LowerBound_W = source.LowerBound_W,
                    UpperBound_W = source.UpperBound_W,
                    UpdatedAt = GETDATE()
                WHEN NOT MATCHED THEN
                    INSERT (Category, RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W)
                    VALUES (source.Category, source.RatedWattage_W, source.Tolerance_pct,
                            source.LowerBound_W, source.UpperBound_W);
                """,
                rows,
            )
        count = conn.execute(text("SELECT COUNT(*) FROM dim.ComplianceRules")).scalar()

    print(f"[SUCCESS] {len(rows)} rules upserted, {count} total in dim.ComplianceRules.")
    print(rules.to_string())


if __name__ == "__main__":
    main()
