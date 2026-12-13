# 🛡️ Quality & Compliance Data Warehouse

> A SQL Server **Star Schema** for electrical product inspections. **Data Shield** validates incoming records and quarantines data errors. The **Rule Engine** checks measured wattage against the limits for each product category.

---

## 📐 Technical Architecture

```mermaid
graph TD
    P["products_tech.csv"] -->|00_load_products.py| DP["dim.DimProducts"]
    R["compliance_rules.csv"] -->|06_load_compliance_rules.py| CR["dim.ComplianceRules"]
    I["inspections_raw.csv"] --> ETL{"03_data_shield_etl.py"}
    DP --> ETL
    D["dim.DimCity + dim.DimDate"] --> ETL
    CR -.-> ETL
    ETL -->|Valid| F["fact.FactInspections"]
    ETL -->|Rejected| Q["fact.Quarantine_Logs"]
    ETL -->|New rejections| A["fact.Quarantine_Alerts"]
    P --> RE["05_rule_engine.py"]
    I --> RE
    CR --> RE
    R -.->|CSV fallback| RE
    RE --> OUT["Results + quarantine CSVs + JSON summary"]
```

### Star Schema

| Table | Purpose |
|---|---|
| `dim.DimProducts` | Product name, category, origin, rated wattage, and energy class by `ProductID` |
| `dim.DimCity` | City name and region by generated `CityID` |
| `dim.DimDate` | Calendar attributes by integer `DateID` (`YYYYMMDD`), with Friday and Saturday as weekends |
| `dim.ComplianceRules` | Reference wattage, tolerance percentage, and inclusive wattage bounds by category |
| `fact.FactInspections` | One row per `InspectionID`, with product, city, and date keys, measured wattage, and the recorded `Result` |
| `fact.Quarantine_Logs` | Rejected record as JSON, reason, source file, and detection time |
| `fact.Quarantine_Alerts` | Counts, rejection percentage, and message for each batch with new rejections |

---

## ⚡ Setup and Execution

### Requirements

- SQL Server 2019+ or LocalDB, Windows Authentication, and Microsoft ODBC Driver 17 for SQL Server.
- SQL Server Management Studio (SSMS) or another client that supports `GO` batches. The Bash runner uses `sqlcmd`.
- Python 3.10+ with the existing project packages. Install `watchdog` only if you use the file watcher.

```bash
python -m pip install pandas numpy pyodbc sqlalchemy tqdm colorama
python -m pip install watchdog  # Optional watcher
```

### Connection Settings

Start the target instance. The Python scripts share the settings in `05_rule_engine.py`, and the Bash runner reads the same server name.

```python
SQL_SERVER = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER = "ODBC Driver 17 for SQL Server"
```

If you use a different instance, update `SQL_SERVER` and connect SSMS to that instance. Keep the database name aligned with both SQL scripts. The Windows account needs permission to create the database and schema objects during setup and to read and write the project tables.

### Fresh Installation

Use the supplied CSVs in `data/`. Run the commands from the project directory.

1. **Create the warehouse** — Execute `01_setup_schema.sql` in SSMS. It creates missing objects and seeds the city and date dimensions. Rerunning it preserves existing inspections.
2. **Check the dimensions** — The supplied cities and valid inspection dates are covered by setup. For other inputs, follow the checks below before ETL.
3. **Load products and rules**, then run **Data Shield** and the **Rule Engine** in this order.

```bash
python 00_load_products.py
python 06_load_compliance_rules.py
python 03_data_shield_etl.py
python 05_rule_engine.py
python 07_auto_inspection_pipeline.py  # Optional for products without inspections
```

The product loader upserts by `ProductID`. The rules loader creates `dim.ComplianceRules` if needed and upserts by `Category`. Run it **before the first ETL** and again after changing the rules CSV. Reload products before processing new product IDs. Neither loader deletes records absent from its CSV.

**Bash alternative** — With Windows Python and `sqlcmd` available in Bash, run `bash run_pipeline.sh` for setup and the five Python steps above. It stops on failure, including SQL errors. It uses the `logs/` directory for per-step logs when present and otherwise prints output to the terminal. It skips mock data generation and the legacy migration.

### City and Date Coverage

Setup seeds 15 sample cities plus `Other` and a calendar from 2022 through the later of 2026 or the current server year. The ETL trims city names and converts dates such as `2024-07-08` to `20240708`.

For a different sample, compare distinct trimmed `City` values and valid, nonfuture `InspectionDate` values in `data/inspections_raw.csv` with the dimensions. You can use a separate staging import in SSMS. Insert only missing entries before ETL.

- **DimCity** — Match the spelling and case in `CityName`, supply `Region`, and let SQL Server assign `CityID`. Use the region mapping in the SQL scripts. An unlisted city needs its own row even if its region is `Other`.
- **DimDate** — Supply `DateID`, `FullDate`, `Year`, `Quarter`, `Month`, `MonthName`, and `IsWeekend`. Rerun setup to extend the calendar into a new year.

### Legacy Upgrade Only

**Skip `04_upgrade_schema.sql` on a fresh installation.** Use it only if `fact.FactInspections` still contains `City` and `InspectionDate`. Back up the legacy database before migration. Run setup to supply the sample dimensions, then run the upgrade once before the Python loaders.

The upgrade derives additional dimension rows from existing facts. An empty fact table supplies no rows. The migration verifies the new keys and adds foreign keys and indexes before removing the old columns in a transaction. It skips a table that already uses `CityID` and `DateID`.

---

## 🔄 ETL Pipeline

### Data Shield

`03_data_shield_etl.py` checks each inspection before loading it. A row can have multiple rejection reasons.

| Field | Validation |
|---|---|
| `InspectionID`, `ProductID` | SQL integer IDs and a matching product |
| `MeasuredWattage` | Finite numeric value that fits `DECIMAL(10, 2)` and does not exceed 5,000 W |
| `InspectionDate` | Valid ISO date, no later than today, with a matching date key |
| `City` | Matching city key |
| `Result` | `Pass` or `Fail` after trimming |

The ETL writes facts, rejection logs, and the batch alert in one transaction. It skips identical input rows, matching facts, and unchanged rejections. Corrected rejections can pass on a later run. Conflicting inspection IDs stop the batch for review. Data Shield reports wattage classifications in memory and keeps the original `Result` in SQL. Missing rules produce `Unknown` during ETL.

### Compliance Reports

`05_rule_engine.py` reads the product and inspection CSVs directly, including inspections rejected by Data Shield. It matches categories to SQL rules and falls back to `compliance_rules.csv` when the SQL client, database, or rules table is unavailable or the table is empty. The JSON report records which source was used.

A measurement at either bound is compliant. Out-of-range values, invalid measurements, and categories without a rule are flagged in `quarantine_records.csv` with a reason. This CSV measures **wattage compliance**. SQL quarantine measures **data quality**. A recorded `Fail` can be a valid inspection.

### Automation

- `07_auto_inspection_pipeline.py` checks for products without inspections in the source or warehouse. It uses the product's rated wattage, today's date, and Riyadh, then applies the SQL rules. An unknown rule yields `Unknown` and `Fail`. Generated rows go through Data Shield and are logged to `auto_inspection_log.csv` after SQL commits. The source CSV stays unchanged.
- `python auto_watcher.py` watches `inspections_raw.csv` for edits or replacement after initial setup. It runs ETL followed by the rule report. Stop it with Ctrl+C.
- `02_generate_mock_data.py` is an optional sample generator for an existing `data/` directory where both product and inspection CSVs are absent. It refuses to overwrite either source. It does not generate compliance rules.

---

## 🗂️ Project Files

| File | Role |
|---|---|
| `01_setup_schema.sql`, `04_upgrade_schema.sql` | Warehouse setup and legacy migration |
| `00_load_products.py`, `06_load_compliance_rules.py` | Product and rule upserts |
| `02_generate_mock_data.py` | Reproducible mock products and inspections |
| `03_data_shield_etl.py` | Inspection validation, SQL loads, and alerts |
| `05_rule_engine.py` | Shared connection settings, CSV readers, compliance checks, and reports |
| `07_auto_inspection_pipeline.py`, `auto_watcher.py`, `run_pipeline.sh` | Automatic inspections, file monitoring, and batch execution |
| `data/products_tech.csv`, `data/inspections_raw.csv`, `data/compliance_rules.csv` | Source data |
| `data/rule_engine_results.csv`, `data/quarantine_records.csv` | Complete rule results and flagged subset |
| `data/rule_engine_report.json` | Overall totals, category counts, rule source, and run time |
| `data/auto_inspection_log.csv` | Historical auto-inspection events across runs. Earlier product catalogs may reuse IDs. |

---

## 📊 Sample Results

The supplied files contain **502 products**, **5,002 inspections**, and **27 rules**. All 502 products already have inspections. The following results use the supplied CSV rules and the setup script's city and date coverage.

| Check | Result |
|---|---:|
| Data Shield — expected valid rows on an empty warehouse | 4,842 |
| Data Shield — expected rejections | 160 (3.20%) |
| Rule Engine — compliant | 411 |
| Rule Engine — non-compliant | 4,591 (91.78%) |

The 160 data errors include 127 readings above 5,000 W, 17 future dates, and 16 missing results. The SQL figures are expectations from input validation. The report figures come from the generated CSV and JSON files.
