"""
Quality & Compliance Data Warehouse  —  Mock Data Generator
=============================================================
Generates two CSV files inside the  data/  folder:

  • products_tech.csv     — 500 realistic home-appliance products
  • inspections_raw.csv   — 5 000 inspection records (includes 50 intentionally
                            corrupted "trap" records for ETL Data-Shield testing)

Dependencies:  pip install pandas faker
"""

import os
import random
from datetime import datetime, timedelta

import pandas as pd
from faker import Faker

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SEED = 42
NUM_PRODUCTS = 500
NUM_INSPECTIONS = 5000
NUM_CORRUPTED = 50                         # ← "The Trap" — bad records count
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

fake = Faker()
Faker.seed(SEED)
random.seed(SEED)

# ---------------------------------------------------------------------------
# Reference data for realistic home appliances
# ---------------------------------------------------------------------------
APPLIANCE_CATALOG: dict[str, list[str]] = {
    "Refrigerator": [
        "FrostGuard 360", "CoolWave Pro", "ArcticKeep Elite", "IceMaster 500",
        "FreshSeal Ultra", "PolarChill X", "ChillStream Max", "GlacierVault",
        "EcoFrost Slim", "CrystalCool Smart",
    ],
    "Washing Machine": [
        "AquaSpin 800", "CleanWave Pro", "TurboWash Elite", "EcoRinse 600",
        "SilentDrum X", "HydroClean Max", "SpinMaster Plus", "PureWash Ultra",
        "QuickCycle 900", "FreshSpin Smart",
    ],
    "Air Conditioner": [
        "BreezeCool 3000", "ArcticAir Pro", "ChillZone X", "CoolStream Elite",
        "FrostWind Max", "IcyBreeze Ultra", "EcoAir Slim", "PolarWind Smart",
        "TempGuard 500", "CoolMist Plus",
    ],
    "Microwave Oven": [
        "HeatWave 700", "QuickChef Pro", "TurboHeat Elite", "WarmPulse X",
        "EcoWarm Max", "SmartHeat Ultra", "RapidCook Plus", "MegaWave 900",
        "ChefMate Slim", "PowerHeat Smart",
    ],
    "Dishwasher": [
        "SparkleClean 400", "AquaJet Pro", "SilentWash Elite", "HydroSpark X",
        "EcoRinse Max", "CrystalClean Ultra", "JetStream Plus", "PureShine 600",
        "QuickDry Smart", "FreshDish Slim",
    ],
    "Water Heater": [
        "HeatFlow 200", "AquaHeat Pro", "ThermalWave Elite", "HotStream X",
        "EcoHeat Max", "BoilMaster Ultra", "WarmWell Plus", "SteamRise 300",
        "QuickHeat Smart", "SolarTherm Slim",
    ],
    "Vacuum Cleaner": [
        "DustBuster 3000", "CleanSweep Pro", "TurboVac Elite", "CycloneDust X",
        "EcoVac Max", "SilentSuction Ultra", "PowerClean Plus", "SmartVac 500",
        "DeepClean Slim", "AirPure Smart",
    ],
    "Electric Oven": [
        "BakeKing 450", "HeatChef Pro", "ThermalBake Elite", "CrispWave X",
        "EcoBake Max", "GoldenCrust Ultra", "SmartOven Plus", "MegaBake 800",
        "ConvectoHeat Slim", "PrecisionBake Smart",
    ],
    "Dryer": [
        "QuickDry 600", "HeatSpin Pro", "TurboDry Elite", "AirFlow X",
        "EcoDry Max", "SilentDry Ultra", "WarmBreeze Plus", "SpinDry 700",
        "SmartDry Slim", "RapidAir Smart",
    ],
    "Blender": [
        "BlendMax 1000", "SmoothiePro X", "TurboPulse Elite", "CrushWave 500",
        "EcoBlend Max", "PowerMix Ultra", "SmartBlend Plus", "IceCrush 800",
        "QuickBlend Slim", "PureMix Smart",
    ],
}

CATEGORIES = list(APPLIANCE_CATALOG.keys())

COUNTRIES = [
    "China", "Germany", "Japan", "South Korea", "United States",
    "Italy", "France", "Turkey", "India", "Mexico",
    "Brazil", "Taiwan", "Sweden", "Thailand", "Vietnam",
]

ENERGY_CLASSES = ["A++", "A+", "A", "B", "C", "D"]

# Typical wattage ranges per category  (min, max)
WATTAGE_RANGES: dict[str, tuple[int, int]] = {
    "Refrigerator":     (100, 400),
    "Washing Machine":  (300, 800),
    "Air Conditioner":  (800, 3500),
    "Microwave Oven":   (600, 1500),
    "Dishwasher":       (1200, 2400),
    "Water Heater":     (1500, 4500),
    "Vacuum Cleaner":   (400, 2200),
    "Electric Oven":    (1000, 3000),
    "Dryer":            (1800, 5000),
    "Blender":          (300, 1500),
}

CITIES = [
    "Riyadh", "Jeddah", "Dammam", "Mecca", "Medina",
    "Tabuk", "Abha", "Khobar", "Jubail", "Najran",
    "Hail", "Yanbu", "Taif", "Buraidah", "Dhahran",
]


# ===================================================================
# 1.  GENERATE  products_tech.csv   (500 rows)
# ===================================================================
def generate_products(n: int = NUM_PRODUCTS) -> pd.DataFrame:
    """Create *n* realistic home-appliance product records."""
    rows: list[dict] = []

    for pid in range(1, n + 1):
        category = random.choice(CATEGORIES)
        base_name = random.choice(APPLIANCE_CATALOG[category])
        # Append a random model suffix to ensure variety
        product_name = f"{base_name} {random.choice(['V2', 'V3', 'X1', 'SE', 'LX', 'GT', 'MK2', 'Pro'])}"
        lo, hi = WATTAGE_RANGES[category]
        rated_wattage = round(random.uniform(lo, hi), 2)

        rows.append(
            {
                "ProductID": pid,
                "ProductName": product_name,
                "Category": category,
                "OriginCountry": random.choice(COUNTRIES),
                "RatedWattage": rated_wattage,
                "EnergyClass": random.choice(ENERGY_CLASSES),
            }
        )

    return pd.DataFrame(rows)


# ===================================================================
# 2.  GENERATE  inspections_raw.csv   (5 000 rows — 50 corrupted)
# ===================================================================
def _random_date(start: datetime, end: datetime) -> str:
    """Return a random date string between *start* and *end*."""
    delta = end - start
    rand_days = random.randint(0, delta.days)
    return (start + timedelta(days=rand_days)).strftime("%Y-%m-%d")


def generate_inspections(
    products_df: pd.DataFrame,
    n: int = NUM_INSPECTIONS,
    n_bad: int = NUM_CORRUPTED,
) -> pd.DataFrame:
    """Create *n* inspection records, intentionally corrupting *n_bad* of them."""

    valid_product_ids = products_df["ProductID"].tolist()
    start_date = datetime(2022, 1, 1)
    end_date = datetime(2025, 12, 31)

    # --- Normal (clean) records -------------------------------------------
    n_clean = n - n_bad
    rows: list[dict] = []

    for iid in range(1, n_clean + 1):
        pid = random.choice(valid_product_ids)
        category = products_df.loc[products_df["ProductID"] == pid, "Category"].iloc[0]
        lo, hi = WATTAGE_RANGES[category]
        measured = round(random.uniform(lo, hi * 1.15), 2)   # slight variance OK

        rows.append(
            {
                "InspectionID": iid,
                "ProductID": pid,
                "InspectionDate": _random_date(start_date, end_date),
                "MeasuredWattage": measured,
                "City": random.choice(CITIES),
                "Result": random.choice(["Pass", "Fail"]),
            }
        )

    # --- Corrupted / impossible records  ("The Trap")  --------------------
    #     Three flavours of corruption, roughly equal splits:
    #       A) MeasuredWattage > 10 000 W   (impossible wattage)
    #       B) InspectionDate in 2099       (future date)
    #       C) Result is missing / NULL     (missing mandatory field)
    # ----------------------------------------------------------------------
    corruption_types = ["impossible_wattage", "future_date", "missing_result"]

    for i in range(n_bad):
        iid = n_clean + 1 + i
        pid = random.choice(valid_product_ids)
        corruption = corruption_types[i % 3]

        if corruption == "impossible_wattage":
            rows.append(
                {
                    "InspectionID": iid,
                    "ProductID": pid,
                    "InspectionDate": _random_date(start_date, end_date),
                    "MeasuredWattage": round(random.uniform(10001, 99999), 2),
                    "City": random.choice(CITIES),
                    "Result": random.choice(["Pass", "Fail"]),
                }
            )
        elif corruption == "future_date":
            future_start = datetime(2099, 1, 1)
            future_end = datetime(2099, 12, 31)
            rows.append(
                {
                    "InspectionID": iid,
                    "ProductID": pid,
                    "InspectionDate": _random_date(future_start, future_end),
                    "MeasuredWattage": round(random.uniform(500, 3000), 2),
                    "City": random.choice(CITIES),
                    "Result": random.choice(["Pass", "Fail"]),
                }
            )
        else:  # missing_result
            rows.append(
                {
                    "InspectionID": iid,
                    "ProductID": pid,
                    "InspectionDate": _random_date(start_date, end_date),
                    "MeasuredWattage": round(random.uniform(500, 3000), 2),
                    "City": random.choice(CITIES),
                    "Result": None,                        # ← deliberately NULL
                }
            )

    # Shuffle so bad records are scattered, not clustered at the end
    random.shuffle(rows)

    # Re-assign sequential InspectionIDs after shuffle
    for idx, row in enumerate(rows, start=1):
        row["InspectionID"] = idx

    return pd.DataFrame(rows)


# ===================================================================
# MAIN
# ===================================================================
def main() -> None:
    # Ensure output directory exists
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # --- Products -------------------------------------------------------
    products_df = generate_products()
    products_path = os.path.join(OUTPUT_DIR, "products_tech.csv")
    products_df.to_csv(products_path, index=False, encoding="utf-8-sig")
    print(f"✅  {len(products_df):,} products  → {products_path}")

    # --- Inspections ----------------------------------------------------
    inspections_df = generate_inspections(products_df)
    inspections_path = os.path.join(OUTPUT_DIR, "inspections_raw.csv")
    inspections_df.to_csv(inspections_path, index=False, encoding="utf-8-sig")

    # Quick stats
    bad_wattage = (inspections_df["MeasuredWattage"] > 10000).sum()
    bad_date = inspections_df["InspectionDate"].apply(
        lambda d: str(d).startswith("2099") if pd.notna(d) else False
    ).sum()
    bad_result = inspections_df["Result"].isna().sum()

    print(f"✅  {len(inspections_df):,} inspections  → {inspections_path}")
    print(f"   ⚠️  Corrupted records injected: {bad_wattage + bad_date + bad_result}")
    print(f"       • Impossible wattage (>10 000 W) : {bad_wattage}")
    print(f"       • Future date (2099)              : {bad_date}")
    print(f"       • Missing Result (NULL)           : {bad_result}")


if __name__ == "__main__":
    main()
