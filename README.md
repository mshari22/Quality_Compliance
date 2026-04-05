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
```
SQL Server (LocalDB or any edition)
Python 3.10+
pip install pandas pyodbc sqlalchemy tqdm colorama
```

### Execution Steps in Order
```bash
# 1️⃣  Create Database (Execute in SQL Server Management Studio)
#     → Open 01_setup_schema.sql and run it

# 2️⃣  Load Products First (Must precede Step 3)
python 00_load_products.py

# 3️⃣  Run Data Shield
python 03_data_shield_etl.py
```

### Connection Settings
The connection is currently configured for **LocalDB** with **Windows Authentication**:
```python
SQL_SERVER = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
```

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
