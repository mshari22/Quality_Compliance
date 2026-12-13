import json
import os
from datetime import datetime
from decimal import Decimal

import numpy as np
import pandas as pd


SQL_SERVER = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER = "ODBC Driver 17 for SQL Server"
CONNECTION_STRING = (
    f"DRIVER={{{SQL_DRIVER}}};SERVER={SQL_SERVER};DATABASE={SQL_DATABASE};"
    "Trusted_Connection=yes;"
)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
PRODUCTS_CSV = os.path.join(DATA_DIR, "products_tech.csv")
INSP_CSV = os.path.join(DATA_DIR, "inspections_raw.csv")
RULES_CSV = os.path.join(DATA_DIR, "compliance_rules.csv")
RULE_COLUMNS = ["Category", "RatedWattage_W", "Tolerance_pct", "LowerBound_W", "UpperBound_W"]
INSPECTION_COLUMNS = ["InspectionID", "ProductID", "InspectionDate", "MeasuredWattage", "City", "Result"]


def get_engine():
    import pyodbc
    from sqlalchemy import create_engine

    return create_engine(
        "mssql+pyodbc://",
        creator=lambda: pyodbc.connect(CONNECTION_STRING),
        fast_executemany=True,
    )


def read_csv(path, columns):
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = df.columns.str.strip()
    if not df.columns.is_unique or not set(columns).issubset(df.columns):
        raise ValueError(f"Expected unique columns in {path} including {columns}")
    return df[columns].apply(lambda col: col.str.strip())


def integer_ids(series):
    values = pd.to_numeric(series, errors="coerce")
    valid = values.between(-2147483648, 2147483647) & (values % 1 == 0)
    return values.where(valid).astype("Int64")


def read_products():
    columns = ["ProductID", "ProductName", "Category", "OriginCountry", "RatedWattage", "EnergyClass"]
    df = read_csv(PRODUCTS_CSV, columns)
    df["ProductID"] = integer_ids(df["ProductID"])
    df["RatedWattage"] = pd.to_numeric(df["RatedWattage"], errors="raise").astype(float)
    if df.empty or df["ProductID"].isna().any() or not df["ProductID"].is_unique:
        raise ValueError("Expected a nonempty product list with unique SQL INT ProductIDs.")
    if not df["RatedWattage"].abs().le(99999999.99).all():
        raise ValueError("RatedWattage must fit DECIMAL(10, 2).")
    for column, size in [("ProductName", 200), ("Category", 100), ("OriginCountry", 100), ("EnergyClass", 10)]:
        if not df[column].str.len().between(1, size).all():
            raise ValueError(f"Invalid {column} in products_tech.csv")
    return df


def read_inspections():
    df = read_csv(INSP_CSV, INSPECTION_COLUMNS).drop_duplicates().copy()
    ids = integer_ids(df["InspectionID"])
    if ids.dropna().duplicated().any():
        raise ValueError("Conflicting rows share an InspectionID in inspections_raw.csv.")
    return df


def normalize_rules(df):
    df = df[RULE_COLUMNS].copy()
    df["Category"] = df["Category"].str.strip()
    categories = df["Category"]
    if (df.empty or categories.isna().any() or not categories.str.len().between(1, 100).all()
            or categories.str.casefold().duplicated().any()):
        raise ValueError("Expected one rule per nonempty category.")
    for column in RULE_COLUMNS[1:]:
        df[column] = pd.to_numeric(df[column], errors="raise").astype(float)
        limit = 999.99 if column == "Tolerance_pct" else 99999999.99
        if not df[column].abs().le(limit).all():
            raise ValueError(f"Invalid value in {column}")
    if (df["RatedWattage_W"] == 0).any() or (df["LowerBound_W"] > df["UpperBound_W"]).any():
        raise ValueError("Check rated wattages and rule bounds.")
    return df.set_index("Category")


def read_rules_csv():
    return normalize_rules(read_csv(RULES_CSV, RULE_COLUMNS))


def deviation_pct(measured, rated):
    if pd.isna(rated) or not np.isfinite(measured):
        return np.nan
    reference = Decimal(str(rated))
    percent = (Decimal(str(measured)) - reference) * 100 / reference
    return float(f"{percent:.2f}")


def database_rules(conn):
    from sqlalchemy import text

    rows = conn.execute(text(
        "SELECT Category, RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W "
        "FROM dim.ComplianceRules"
    )).fetchall()
    if not rows:
        return None
    return normalize_rules(pd.DataFrame.from_records(rows, columns=RULE_COLUMNS))


def load_rules():
    try:
        from sqlalchemy.exc import SQLAlchemyError
        import pyodbc
    except ImportError:
        print("[RULES] SQL client unavailable. Using compliance_rules.csv.")
    else:
        try:
            with get_engine().connect() as conn:
                rules = database_rules(conn)
            if rules is not None:
                rules.attrs["source"] = "dim.ComplianceRules"
                return rules
            print("[RULES] SQL rules table is empty. Using compliance_rules.csv.")
        except (SQLAlchemyError, pyodbc.Error) as exc:
            print(f"[RULES] SQL unavailable ({type(exc).__name__}). Using compliance_rules.csv.")

    rules = read_rules_csv()
    rules.attrs["source"] = "compliance_rules.csv"
    return rules


class RuleEngine:
    def __init__(self):
        self.rules = load_rules()
        self.results_ = None

    def ingest(self, data: pd.DataFrame, category_col: str = "Category",
               wattage_col: str = "MeasuredWattage") -> pd.DataFrame:
        df = data.copy()
        self.category_col = category_col
        df[category_col] = df[category_col].astype("string").str.strip().fillna("")
        df[wattage_col] = pd.to_numeric(df[wattage_col], errors="coerce").astype(float)
        df = df.join(self.rules, on=category_col, how="left", validate="many_to_one")

        measured = df[wattage_col]
        rated = df["RatedWattage_W"]
        valid = np.isfinite(measured)
        df["Deviation_pct"] = [deviation_pct(w, r) for w, r in zip(measured, rated)]
        accepted = valid & rated.notna() & measured.between(df["LowerBound_W"], df["UpperBound_W"])
        df["Status"] = np.where(accepted, "Compliant", "Non-Compliant")
        df["QuarantineFlag"] = ~accepted

        deviation = " (Dev: " + df["Deviation_pct"].astype(str) + "%)"
        df["Reason"] = np.select(
            [rated.isna(), ~valid, measured > df["UpperBound_W"], measured < df["LowerBound_W"]],
            [
                "Unknown category - no matching rule",
                "Invalid measured wattage",
                "OVER: " + measured.round(2).astype(str) + "W > upper bound "
                + df["UpperBound_W"].astype(str) + "W" + deviation,
                "UNDER: " + measured.round(2).astype(str) + "W < lower bound "
                + df["LowerBound_W"].astype(str) + "W" + deviation,
            ],
            default="Within accepted tolerance range",
        )
        self.timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        df["ValidatedAt"] = self.timestamp
        self.results_ = df
        return df

    def quarantine(self) -> pd.DataFrame:
        self._check()
        return self.results_[self.results_["QuarantineFlag"]].copy()

    def compliant(self) -> pd.DataFrame:
        self._check()
        return self.results_[~self.results_["QuarantineFlag"]].copy()

    def report(self) -> dict:
        self._check()
        df = self.results_
        total = len(df)
        rejected = int(df["QuarantineFlag"].sum())
        by_category = (
            df.groupby([self.category_col, "Status"]).size().unstack(fill_value=0)
            .reindex(columns=["Compliant", "Non-Compliant"], fill_value=0)
            .to_dict(orient="index")
        )
        return {
            "RunTimestamp": self.timestamp,
            "Engine": "Data Shield Rule Engine v2.0",
            "RulesSource": self.rules.attrs["source"],
            "TotalRecords": total,
            "Compliant": total - rejected,
            "NonCompliant": rejected,
            "QuarantineRate_pct": round(rejected / total * 100, 2) if total else 0,
            "RulesApplied": len(self.rules),
            "ByCategory": by_category,
        }

    def save(self, output_dir: str = DATA_DIR) -> None:
        report = json.dumps(self.report(), indent=2, ensure_ascii=False, allow_nan=False)
        full = os.path.join(output_dir, "rule_engine_results.csv")
        quar = os.path.join(output_dir, "quarantine_records.csv")
        rep = os.path.join(output_dir, "rule_engine_report.json")
        self.results_.to_csv(full, index=False, encoding="utf-8-sig", lineterminator="\n")
        self.quarantine().to_csv(quar, index=False, encoding="utf-8-sig", lineterminator="\n")
        with open(rep, "w", encoding="utf-8", newline="\n") as f:
            f.write(report + "\n")
        print(f"[SAVED] Results, quarantine and report in {output_dir}")

    def _check(self):
        if self.results_ is None:
            raise RuntimeError("No data ingested. Call .ingest(df) first.")


def main():
    products = read_products()
    inspections = read_inspections()
    categories = products.set_index("ProductID")["Category"]
    inspections["Category"] = integer_ids(inspections["ProductID"]).map(categories)
    merged = inspections[["InspectionID", "ProductID", "Category", "MeasuredWattage"]]

    engine = RuleEngine()
    engine.ingest(merged)
    report = engine.report()
    print(f"[DATA SHIELD] {report['TotalRecords']:,} inspections, "
          f"{report['RulesApplied']} rules from {report['RulesSource']}")
    print(f"Compliant: {report['Compliant']:,} | Non-Compliant: {report['NonCompliant']:,} "
          f"({report['QuarantineRate_pct']}%)")
    for category, counts in report["ByCategory"].items():
        print(f"  {category or 'Unknown':<22} Pass: {counts['Compliant']:>5} "
              f"Fail: {counts['Non-Compliant']:>5}")
    engine.save()


if __name__ == "__main__":
    main()
