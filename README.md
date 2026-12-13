# 🛡️ Quality & Compliance Data Warehouse

> A comprehensive system for managing electrical product inspection data using a Data Warehouse built on a **Star Schema** with an intelligent **Data Shield** system that automatically quarantines corrupt records.

---

## 📐 Technical Architecture

```mermaid
graph TD
    A["📄 products_tech.csv"] -->|00_load_products.py| B["⭐ dim.DimProducts"]
    C["📄 inspections_raw.csv"] -->|03_data_shield_etl.py| D{"🔍 Validation Engine"}
    D -->|✅ Valid Record| E["📊 fact.FactInspections"]
    D -->|🚫 Corrupt Record| F["🔒 fact.Quarantine_Logs"]
    B -.->|FK| E
```

### Star Schema

| Layer | Table | Description |
|--------|--------|-------|
| **Dimension** | `dim.DimProducts` | Master data for products: Name, Category, Origin Country, Rated Wattage, Energy Class |
| **Fact** | `fact.FactInspections` | Field inspection records linked to products via `Foreign Key` |
| **Quarantine** | `fact.Quarantine_Logs` | Rejected records stored in `JSON` format with rejection reason and detection timestamp |

---

## 🔄 ETL Pipeline

### Stage 1 — Schema & Dimensions Setup
```
01_setup_schema.sql    →  Create database, tables, and indexes
02_generate_mock_data.py  →  Generate test data with intentionally corrupt records
00_load_products.py    →  Load products to dim.DimProducts (Bulk Insert with Upsert)
```

### Stage 2 — Data Shield
```
03_data_shield_etl.py  →  Extract → Validate → Load
```

**Validation Engine enforces three rules:**

| # | Rule | Explanation |
|---|---------|---------|
| 1 | `MeasuredWattage > 5000` | Measured wattage exceeds the logical limit |
| 2 | `InspectionDate > Today` | Inspection date is in the future (impossible data) |
| 3 | `Result IS NULL / EMPTY` | Inspection result is missing or empty |

> Any record violating **one or more rules** is converted to `JSON` and routed to the quarantine table with a detailed error message — instead of terminating the entire ETL process.

---

## 🗂️ File Structure

```
Quality_Compliance/
├── 00_load_products.py          ← Load products to the Dimension table
├── 01_setup_schema.sql          ← Build the database and tables
├── 02_generate_mock_data.py     ← Generate test data (with intentional errors)
├── 03_data_shield_etl.py        ← Main data processing pipeline (Data Shield)
├── README.md                    ← This file
└── data/
    ├── products_tech.csv        ← Master product data
    └── inspections_raw.csv      ← Daily inspections (some intentionally corrupt)
```

---

## ⚡ Setup and Execution

### Requirements

- **SQL Server 2019+** (LocalDB or another edition), with a running instance and SQL Server Management Studio (SSMS) or another client that supports `GO` batches.
- **Microsoft ODBC Driver 17 for SQL Server**, matching the Python installation's architecture.
- **Python 3.10+**, with the packages below. The current products loader uses `DataFrame.map`, so use **pandas 2.1+**.
- A Windows account with permission to create the database, schemas, tables, and indexes, and to read/write project tables. The committed setup script also requires permission to drop the database.

```bash
pip install "pandas>=2.1" pyodbc sqlalchemy tqdm colorama numpy
```

Use the supplied `data/products_tech.csv`, `data/inspections_raw.csv`, and `data/compliance_rules.csv`. If you need to regenerate the product and inspection samples, install `faker` and run `python 02_generate_mock_data.py` **before loading products or seeding dimensions**. This overwrites those two CSV files; it does not generate compliance rules.

### Connection Settings

The three Python loaders (`00_load_products.py`, `03_data_shield_etl.py`, and `06_load_compliance_rules.py`) are configured for **LocalDB** with **Windows Authentication**:

```python
SQL_SERVER = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER = "ODBC Driver 17 for SQL Server"
```

Create/start the named LocalDB instance or update these settings in all three scripts to match your server. Connect SSMS to the same instance. The connection strings use `Trusted_Connection=yes`; SQL Authentication requires manually adapting them. Run Python commands from the project directory; CSV paths are resolved relative to the scripts.

### Execution Steps in Order

> **Database reset warning:** The committed version of `01_setup_schema.sql` **drops and recreates `Quality_Compliance_DW` if it already exists**, disconnecting users and rolling back active transactions. All existing project data is lost. Back up anything you need before executing it.
>
> **Local version difference:** The currently modified working copy of `01_setup_schema.sql` creates the database only if missing, but still **drops and recreates `fact.FactInspections`**, deleting its records. It also creates `DimCity`, `DimDate`, and `Quarantine_Alerts`, and seeds static cities and dates from 2022–2026. Check which version you are using before following the schema steps below.

1. **Create the schema** — Execute `01_setup_schema.sql` in SSMS, taking the reset warning above into account.
2. **Upgrade the original schema, if needed** — When using the committed setup script, execute `04_upgrade_schema.sql` next, before the first ETL load. It creates `dim.DimCity`, `dim.DimDate`, and `fact.Quarantine_Alerts`, and replaces `City` / `InspectionDate` in the fact table with `CityID` / `DateID` and foreign keys. **Skip this step with the modified setup script**, which already creates that structure. The upgrade references the old columns and creates indexes without existence checks, so it is not safe to rerun against the upgraded schema.
3. **Load products** — Run `python 00_load_products.py` to upsert `data/products_tech.csv` into `dim.DimProducts`. Every inspection's `ProductID` must have a matching product before ETL.
4. **Populate and verify city/date dimensions** — Complete the manual sample-data setup below before loading inspections. The products loader does not populate these dimensions.
5. **Load compliance rules** — Run `python 06_load_compliance_rules.py` after the database and `dim` schema exist, and **before the first ETL** so classification can use the rules. It creates `dim.ComplianceRules` if needed and upserts the CSV by `Category`. Rerun it after editing `data/compliance_rules.csv`, before the next ETL run.
6. **Run Data Shield** — Only after products, city/date mappings, and rules are ready, run `python 03_data_shield_etl.py`.

```bash
# 1️⃣  Execute 01_setup_schema.sql in SSMS (see reset warning)
# 2️⃣  Execute 04_upgrade_schema.sql only for the original schema

# 3️⃣  Load Products
python 00_load_products.py

# 4️⃣  Manually seed/verify DimCity and DimDate from inspections_raw.csv

# 5️⃣  Load Compliance Rules
python 06_load_compliance_rules.py

# 6️⃣  Run Data Shield
python 03_data_shield_etl.py
```

### First-Load Dimension Setup

`04_upgrade_schema.sql` populates both dimensions from **existing inspection records**. On a fresh database, `fact.FactInspections` is empty, so those inserts produce no dimension rows. Running the upgrade alone is not enough to prepare the first load.

Manually import `data/inspections_raw.csv` into a separate staging table using SSMS, or prepare a one-time Python/SQL seed using that CSV. Do not load raw rows directly into `fact.FactInspections`. Use the staging data as follows:

- **`dim.DimCity`** — Select distinct, nonempty `City` values, trim surrounding whitespace to match the ETL lookup, and insert missing names into `CityName`. Let SQL Server generate the identity `CityID`; provide the required `Region`. Follow the upgrade's mapping: Riyadh/Buraidah → Central; Jeddah/Mecca/Medina/Taif/Yanbu → Western; Dammam/Khobar/Dhahran/Jubail → Eastern; Abha/Najran → Southern; Tabuk/Hail → Northern; other cities → Other. Keep one row per city name and preserve spelling/case for the Python lookup.
- **`dim.DimDate`** — Parse distinct `InspectionDate` values and insert missing dates with all required fields: integer `DateID` in `YYYYMMDD` format, `FullDate`, `Year`, `Quarter`, `Month`, `MonthName`, and `IsWeekend`. For example, `2024-07-08` becomes `DateID = 20240708`. Cover every date that can pass ETL validation, or generate a continuous calendar spanning those dates. Invalid dates and deliberately future-dated samples are quarantined and need no date key for this load. Set `IsWeekend` for Friday/Saturday explicitly; the scripts' `DATEPART(WEEKDAY, ...) IN (6, 7)` expression assumes `SET DATEFIRST 7`.
- **Check coverage before ETL** — Ensure every otherwise valid inspection resolves to a product, a city, and a date row. Insert only missing dimension entries, matching cities by `CityName` and dates by `DateID`. With the modified setup script, verify its static city list and 2022–2026 calendar against the actual CSV and add any missing entries.

The ETL reads city mappings and calculates date keys; it does **not** create missing dimension rows. An unknown city becomes `CityID = -1`, and a missing city/date key causes a foreign-key failure rather than automatic quarantine. The staging import, dimension seeding, and coverage checks require manual setup; there is no dedicated CSV dimension loader.

**Compliance classification:** If the rules table is unavailable, ETL continues with `ComplianceStatus = Unknown`; unmatched product categories are also classified as `Unknown`. Ensure rule categories match the product CSV. The current ETL calculates classification in memory but does not insert `ComplianceStatus` into `fact.FactInspections`, so loading rules later does not backfill stored inspection classifications.

---

## 📊 Expected Results

After running `03_data_shield_etl.py` on the inspections file:

| Metric | Expected Value |
|--------|-----------------|
| Total Records | ~5,000 |
| Valid Records → `FactInspections` | The vast majority |
| Corrupt Records → `Quarantine_Logs` | Dozens of records (intentional errors) |

**Examples of planted corrupt records:**
- Impossible wattage (e.g., `94,894 W`)
- Future dates (e.g., `2099-03-19`)
- Empty inspection results

---

## 🛠️ Technologies Used

| Technology | Use Case |
|---------|----------|
| **SQL Server / LocalDB** | Database Engine |
| **T-SQL** | Schema definition (DDL) and Constraints |
| **Python 3** | Processing pipeline language |
| **pandas** | Reading and processing CSV files |
| **pyodbc** | Direct database connection (Bulk Insert) |
| **SQLAlchemy** | Engine connection management |
| **tqdm** | Visual progress bar during processing |
| **colorama** | Terminal output styling |

---

## 💡 Technical Concepts Applied

- **Star Schema** — Decoupling dimensions from facts to optimize analytical queries
- **Quarantine Pattern** — Isolating corrupt data instead of rejecting the entire file
- **Row-Level Validation** — Inspecting every individual record
- **Fault Tolerance** — Continuous processing even when corrupt data is present
- **Bulk Insert** — Optimizing performance using `fast_executemany`
- **Data Integrity Constraints** — `CHECK` and `FOREIGN KEY` at the database level
