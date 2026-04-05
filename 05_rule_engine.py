"""
Data Shield  -  Rule Engine v2.0
==================================
Loads compliance rules from dim.ComplianceRules (DB-first).
Falls back to compliance_rules.csv if DB is unavailable.

    python 05_rule_engine.py
"""

import json
import os
import warnings
from datetime import datetime

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", message=".*Unrecognized server version.*")

# ── Connection ─────────────────────────────────────────────────
SQL_SERVER   = r"(localdb)\MeshariServer"
SQL_DATABASE = "Quality_Compliance_DW"
SQL_DRIVER   = "ODBC Driver 17 for SQL Server"

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
RULES_CSV    = os.path.join(BASE_DIR, "data", "compliance_rules.csv")


# ==============================================================
#  1.  LOAD RULES — DB-first, CSV fallback
# ==============================================================
def load_rules() -> pd.DataFrame:
    """
    Load compliance rules from dim.ComplianceRules.
    Falls back to compliance_rules.csv if DB is unavailable.
    Returns DataFrame indexed by Category.
    """
    try:
        import pyodbc
        from sqlalchemy import create_engine, text

        raw = (
            f"DRIVER={{{SQL_DRIVER}}};"
            f"SERVER={SQL_SERVER};"
            f"DATABASE={SQL_DATABASE};"
            f"Trusted_Connection=yes;"
        )
        engine = create_engine(
            "mssql+pyodbc://",
            creator=lambda: pyodbc.connect(raw),
            fast_executemany=True,
        )
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT Category, RatedWattage_W, Tolerance_pct, "
                     "LowerBound_W, UpperBound_W FROM dim.ComplianceRules")
            ).fetchall()
        df = pd.DataFrame(
            rows,
            columns=["Category", "RatedWattage_W", "Tolerance_pct", "LowerBound_W", "UpperBound_W"]
        )
        print(f"  [RULES] Loaded {len(df)} rules from dim.ComplianceRules (DB)")
        return df.set_index("Category")

    except Exception as e:
        print(f"  [RULES] DB unavailable ({e.__class__.__name__}). "
              f"Falling back to compliance_rules.csv")
        df = pd.read_csv(RULES_CSV)
        print(f"  [RULES] Loaded {len(df)} rules from compliance_rules.csv (CSV)")
        return df.set_index("Category")


# ==============================================================
#  2.  RULE ENGINE CLASS
# ==============================================================
class RuleEngine:
    """
    Zero-manual-entry compliance engine for Data Shield.

    Usage:
        engine = RuleEngine()               # loads rules from DB
        results = engine.ingest(df)
        engine.save(output_dir="data/")
    """

    def __init__(self):
        self.rules    = load_rules()
        self.results_ = None

    # ----------------------------------------------------------
    #  CORE INGESTION  (fully vectorised - no Python row-loops)
    # ----------------------------------------------------------
    def ingest(
        self,
        data:         pd.DataFrame,
        category_col: str = "Category",
        wattage_col:  str = "MeasuredWattage",
    ) -> pd.DataFrame:
        """
        Validate a batch of product records against the rule table.

        Auto-assigns:
          - RatedWattage_W, Tolerance_pct, LowerBound_W, UpperBound_W
          - Deviation_pct
          - Status: 'Compliant' or 'Non-Compliant'
          - QuarantineFlag: True if Non-Compliant
          - Reason: human-readable explanation
        """
        df = data.copy()
        df[wattage_col] = pd.to_numeric(df[wattage_col], errors="coerce")

        # Auto-fetch rules per category (vectorised join)
        df = df.join(self.rules, on=category_col, how="left")

        # Compute bounds & deviation
        df["Deviation_pct"] = (
            ((df[wattage_col] - df["RatedWattage_W"]) / df["RatedWattage_W"]) * 100
        ).round(2)

        # Auto-classification (vectorised, zero manual entry)
        unknown  = df["RatedWattage_W"].isna()
        in_range = df[wattage_col].between(df["LowerBound_W"], df["UpperBound_W"])

        df["Status"]        = np.where(in_range & ~unknown, "Compliant", "Non-Compliant")
        df["QuarantineFlag"] = df["Status"] == "Non-Compliant"

        # Auto-generate reason strings (vectorised)
        df["Reason"] = np.select(
            [
                unknown,
                df[wattage_col] > df["UpperBound_W"],
                df[wattage_col] < df["LowerBound_W"],
            ],
            [
                "Unknown category — not in dim.ComplianceRules",
                "OVER: " + df[wattage_col].round(2).astype(str)
                    + "W > upper bound " + df["UpperBound_W"].astype(str) + "W"
                    + " (Dev: " + df["Deviation_pct"].astype(str) + "%)",
                "UNDER: " + df[wattage_col].round(2).astype(str)
                    + "W < lower bound " + df["LowerBound_W"].astype(str) + "W"
                    + " (Dev: " + df["Deviation_pct"].astype(str) + "%)",
            ],
            default="Within accepted tolerance range",
        )

        df["ValidatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.results_ = df
        return df

    # ----------------------------------------------------------
    #  ACCESSORS
    # ----------------------------------------------------------
    def quarantine(self) -> pd.DataFrame:
        """Non-Compliant records only."""
        self._check()
        return self.results_[self.results_["QuarantineFlag"]].copy()

    def compliant(self) -> pd.DataFrame:
        """Compliant records only."""
        self._check()
        return self.results_[~self.results_["QuarantineFlag"]].copy()

    # ----------------------------------------------------------
    #  REPORT
    # ----------------------------------------------------------
    def report(self) -> dict:
        self._check()
        df    = self.results_
        total = len(df)
        n_ok  = (df["Status"] == "Compliant").sum()
        n_q   = (df["Status"] == "Non-Compliant").sum()

        by_cat = (
            df.groupby("Category")["Status"]
            .value_counts().unstack(fill_value=0).to_dict(orient="index")
        )
        return {
            "RunTimestamp"      : datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Engine"            : "Data Shield Rule Engine v2.0",
            "RulesSource"       : "dim.ComplianceRules",
            "TotalRecords"      : int(total),
            "Compliant"         : int(n_ok),
            "NonCompliant"      : int(n_q),
            "QuarantineRate_pct": round(n_q / total * 100, 2) if total else 0,
            "RulesApplied"      : len(self.rules),
            "ByCategory"        : by_cat,
        }

    # ----------------------------------------------------------
    #  SAVE
    # ----------------------------------------------------------
    def save(self, output_dir: str = "data/") -> None:
        self._check()
        os.makedirs(output_dir, exist_ok=True)

        full = os.path.join(output_dir, "rule_engine_results.csv")
        quar = os.path.join(output_dir, "quarantine_records.csv")
        rep  = os.path.join(output_dir, "rule_engine_report.json")

        self.results_.to_csv(full, index=False, encoding="utf-8-sig")
        self.quarantine().to_csv(quar, index=False, encoding="utf-8-sig")
        with open(rep, "w", encoding="utf-8") as f:
            json.dump(self.report(), f, indent=2, ensure_ascii=False)

        print(f"  [SAVED] Full results    -> {full}")
        print(f"  [SAVED] Quarantine      -> {quar}")
        print(f"  [SAVED] Report (JSON)   -> {rep}")

    def _check(self):
        if self.results_ is None:
            raise RuntimeError("No data ingested. Call .ingest(df) first.")


# ==============================================================
#  3.  MAIN — full automated pipeline
# ==============================================================
def main():
    SEP = "=" * 64
    print(f"\n{SEP}")
    print("  [DATA SHIELD]  Rule Engine v2.0  —  Automated Pipeline")
    print(SEP)

    PRODUCTS_CSV = os.path.join(BASE_DIR, "data", "products_tech.csv")
    INSP_CSV     = os.path.join(BASE_DIR, "data", "inspections_raw.csv")

    products    = pd.read_csv(PRODUCTS_CSV)
    products.columns = products.columns.str.strip()
    inspections = pd.read_csv(INSP_CSV)
    inspections.columns = inspections.columns.str.strip()

    print(f"\n  Products loaded    : {len(products):,}")
    print(f"  Inspections loaded : {len(inspections):,}")

    # Merge category into inspections
    merged = inspections.merge(
        products[["ProductID", "Category"]], on="ProductID", how="left"
    )[["InspectionID", "ProductID", "Category", "MeasuredWattage"]]

    # Run engine
    engine  = RuleEngine()
    results = engine.ingest(merged)
    rep     = engine.report()

    # -- Summary --
    print(f"\n  {'Result':<20} {'Count':>7}   {'Rate':>7}")
    print(f"  {'-'*38}")
    print(f"  {'Compliant':<20} {rep['Compliant']:>7,}   "
          f"{100 - rep['QuarantineRate_pct']:>6.1f}%")
    print(f"  {'Non-Compliant':<20} {rep['NonCompliant']:>7,}   "
          f"{rep['QuarantineRate_pct']:>6.1f}%  -> Quarantined")
    print(f"  {'-'*38}")
    print(f"  {'TOTAL':<20} {rep['TotalRecords']:>7,}")
    print(f"\n  Rules Applied : {rep['RulesApplied']} categories from {rep['RulesSource']}")

    # -- Category breakdown --
    print(f"\n  {'Category':<22} {'Rated(W)':>9} {'Tol%':>5} "
          f"{'Pass':>6} {'Fail':>6} {'Fail%':>7}")
    print(f"  {'-'*60}")
    for cat, row in engine.rules.iterrows():
        sub  = results[results["Category"] == cat]
        if sub.empty:
            continue
        n_ok = (sub["Status"] == "Compliant").sum()
        n_q  = (sub["Status"] == "Non-Compliant").sum()
        pct  = round(n_q / len(sub) * 100, 1)
        print(f"  {cat:<22} {row['RatedWattage_W']:>9.0f} "
              f"{row['Tolerance_pct']:>4.0f}% "
              f"{n_ok:>6} {n_q:>6} {pct:>6.1f}%")

    # -- Save --
    print()
    engine.save(output_dir=os.path.join(BASE_DIR, "data"))

    print(f"\n{SEP}")
    print("  Rule Engine complete. Zero manual entries required.")
    print(SEP + "\n")


if __name__ == "__main__":
    main()
