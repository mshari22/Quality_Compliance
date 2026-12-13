import json
import math
from collections import Counter
from contextlib import closing
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from importlib import import_module

import pandas as pd
from colorama import Fore, init as colorama_init
from tqdm import tqdm

warehouse = import_module("05_rule_engine")
SOURCE_FILE_LABEL = "inspections_raw.csv"
MAX_WATTAGE = 5000


def validate_row(row) -> tuple[bool, str]:
    errors = []
    try:
        watts = float(row["MeasuredWattage"])
        if not math.isfinite(watts) or abs(watts) > 99999999.99:
            errors.append("MeasuredWattage must fit DECIMAL(10, 2)")
        elif watts > MAX_WATTAGE:
            errors.append(f"MeasuredWattage ({watts}) exceeds {MAX_WATTAGE} W")
    except (ValueError, TypeError, OverflowError):
        errors.append("MeasuredWattage is not a valid number")

    try:
        inspection_date = date.fromisoformat(str(row["InspectionDate"]).strip())
        if inspection_date > date.today():
            errors.append("InspectionDate is in the future")
    except ValueError:
        errors.append("InspectionDate is invalid")

    result = row.get("Result")
    if pd.isna(result) or not str(result).strip():
        errors.append("Result field is empty or missing")
    elif str(result).strip() not in ("Pass", "Fail"):
        errors.append("Result must be Pass or Fail")
    return not errors, " | ".join(errors)


def record_key(row):
    # Older JSON logs include derived rule columns and numeric IDs.
    values = []
    for name in warehouse.INSPECTION_COLUMNS:
        value = row.get(name)
        value = "" if pd.isna(value) else str(value).strip()
        if name in ("InspectionID", "ProductID", "MeasuredWattage") and value.endswith(".0"):
            value = value[:-2]
        values.append(value)
    return tuple(values)


def existing_facts(conn):
    # Keep the key range locked through the insert, including concurrent watcher runs.
    rows = conn.exec_driver_sql(
        "SELECT InspectionID, ProductID, DateID, MeasuredWattage, CityID, Result "
        "FROM fact.FactInspections WITH (UPDLOCK, HOLDLOCK)"
    )
    return {iid: (pid, date_id, float(watts), city_id, result)
            for iid, pid, date_id, watts, city_id, result in rows}


def existing_rejections(conn, source):
    rows = conn.exec_driver_sql(
        "SELECT RawData FROM fact.Quarantine_Logs WITH (UPDLOCK, HOLDLOCK) WHERE SourceFile = ?",
        (source,),
    )
    keys = set()
    for (raw,) in rows:
        try:
            record = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(record, dict):
            keys.add(record_key(record))
    return keys


def load_batch(conn, inspections, source, facts, rejected):
    products = dict(conn.exec_driver_sql("SELECT ProductID, Category FROM dim.DimProducts").fetchall())
    cities = {}
    for name, city_id in conn.exec_driver_sql("SELECT CityName, CityID FROM dim.DimCity"):
        name = name.strip()
        if name in cities:
            raise ValueError(f"Ambiguous city in dim.DimCity: {name}")
        cities[name] = city_id
    dates = {key for key, full_date in conn.exec_driver_sql("SELECT DateID, FullDate FROM dim.DimDate")
             if key == int(full_date.strftime("%Y%m%d"))}
    if not products or not cities or not dates:
        raise ValueError("Load products and seed DimCity and DimDate before ETL.")

    accepted, quarantine = [], []
    to_classify = []
    ids = warehouse.integer_ids(inspections["InspectionID"])
    product_ids = warehouse.integer_ids(inspections["ProductID"])
    rows = zip(inspections.to_dict("records"), ids, product_ids)
    for row, iid, pid in tqdm(rows, total=len(inspections), desc="Validating", ncols=70):
        valid, message = validate_row(row)
        errors = [] if valid else [message]
        if pd.isna(iid):
            errors.append("Invalid InspectionID")
        if pd.isna(pid) or pid not in products:
            errors.append("Invalid or unknown ProductID")
        city_id = cities.get(str(row["City"]).strip())
        if city_id is None:
            errors.append("City not found in dim.DimCity")
        if valid:
            date_id = int(date.fromisoformat(str(row["InspectionDate"]).strip()).strftime("%Y%m%d"))
            if date_id not in dates:
                errors.append("InspectionDate not found in dim.DimDate")

        if errors:
            key = record_key(row)
            if key not in rejected:
                raw = json.dumps(row, ensure_ascii=False, allow_nan=False)
                quarantine.append((raw, " | ".join(errors), source))
                rejected.add(key)
                to_classify.append((pid, row["MeasuredWattage"]))
            continue

        # Match SQL DECIMAL(10, 2) on insert and on subsequent comparisons.
        watts = Decimal(str(row["MeasuredWattage"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        values = (int(pid), date_id, float(watts), city_id, str(row["Result"]).strip())
        if iid in facts:
            if facts[iid] != values:
                raise ValueError(f"InspectionID {iid} conflicts with an existing fact.")
            continue
        facts[int(iid)] = values
        accepted.append((int(iid), *values))
        to_classify.append((pid, row["MeasuredWattage"]))

    total = len(accepted) + len(quarantine)
    if not total:
        print("[DATA SHIELD] No new inspections or rejections.")
        return 0, 0

    rules = None
    if conn.exec_driver_sql("SELECT OBJECT_ID(N'dim.ComplianceRules', N'U')").scalar() is not None:
        rules = warehouse.database_rules(conn)
    classifications = Counter()
    for pid, measured in to_classify:
        category = products.get(pid, "").strip()
        if rules is None or category not in rules.index:
            classifications["Unknown"] += 1
        else:
            rule = rules.loc[category]
            watts = pd.to_numeric(measured, errors="coerce")
            within = rule["LowerBound_W"] <= watts <= rule["UpperBound_W"]
            classifications["Compliant" if within else "Non-Compliant"] += 1
    print(f"[AUTO-CLASSIFY] New inspections: {dict(classifications)}")

    with closing(conn.connection.cursor()) as cursor:
        if accepted:
            cursor.fast_executemany = True
            cursor.executemany(
                "INSERT INTO fact.FactInspections "
                "(InspectionID, ProductID, DateID, MeasuredWattage, CityID, Result) "
                "VALUES (?, ?, ?, ?, ?, ?)", accepted,
            )
        if quarantine:
            cursor.fast_executemany = False
            cursor.executemany(
                "INSERT INTO fact.Quarantine_Logs (RawData, ErrorMessage, SourceFile) "
                "VALUES (?, ?, ?)", quarantine,
            )
            failed = len(quarantine)
            cursor.execute(
                "INSERT INTO fact.Quarantine_Alerts "
                "(FailedRecords, TotalRecords, QuarantineRate, AlertMessage) VALUES (?, ?, ?, ?)",
                failed, total, round(100 * failed / total, 2),
                f"Data Shield Alert: {failed} out of {total} records failed validation.",
            )
    return len(accepted), len(quarantine)


def main():
    colorama_init(autoreset=True)
    inspections = warehouse.read_inspections()
    if inspections.empty:
        print("[DATA SHIELD] No inspections in the source file.")
        return
    engine = warehouse.get_engine()
    with engine.begin() as conn:
        facts = existing_facts(conn)
        rejected = existing_rejections(conn, SOURCE_FILE_LABEL)
        loaded, failed = load_batch(conn, inspections, SOURCE_FILE_LABEL, facts, rejected)

    print(f"{Fore.GREEN}[ETL SUMMARY] {loaded:,} inspections loaded, {failed:,} quarantined.")


if __name__ == "__main__":
    main()
