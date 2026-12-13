#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# Use the same Windows interpreter and LocalDB connection as the Python loaders.
for candidate in python python3; do
    if command -v "$candidate" >/dev/null && "$candidate" -B -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
        python_cmd=$candidate
        break
    fi
done
if [[ -z ${python_cmd:-} ]] || ! command -v sqlcmd >/dev/null; then
    echo "[FAILED] Python 3.10+ and sqlcmd are required." >&2
    exit 1
fi

export PYTHONDONTWRITEBYTECODE=1
export PYTHONUTF8=1
server=$("$python_cmd" -c 'from importlib import import_module
import pyodbc, sqlalchemy, colorama, tqdm
print(import_module("05_rule_engine").SQL_SERVER, end="")')

# Sample generation and the legacy migration are separate, manual operations.
scripts=(
    01_setup_schema.sql
    00_load_products.py
    06_load_compliance_rules.py
    03_data_shield_etl.py
    05_rule_engine.py
    07_auto_inspection_pipeline.py
)

for file in "${scripts[@]}" data/{products_tech,inspections_raw,compliance_rules,auto_inspection_log}.csv; do
    if [[ ! -f "$file" ]]; then
        echo "[FAILED] Missing $file" >&2
        exit 1
    fi
done

run_step() {
    if [[ $1 == *.sql ]]; then
        sqlcmd -S "$server" -E -b -i "$1" || return 1
        sqlcmd -S "$server" -E -b -d Quality_Compliance_DW -Q "
            IF COL_LENGTH('fact.FactInspections', 'City') IS NOT NULL
               OR COL_LENGTH('fact.FactInspections', 'InspectionDate') IS NOT NULL
                THROW 50001, 'Legacy schema. Review and run 04_upgrade_schema.sql manually.', 1;"
    else
        "$python_cmd" "$1"
    fi
}

timestamp=$(date +"%Y%m%d_%H%M%S")
for script in "${scripts[@]}"; do
    echo "[INFO] Running $script"
    if [[ -d logs ]]; then
        log_file="logs/${script%.*}_${timestamp}.log"
        if ! run_step "$script" > "$log_file" 2>&1; then
            echo "[FAILED] $script. See $log_file" >&2
            exit 1
        fi
        echo "[SUCCESS] $script. See $log_file"
    else
        run_step "$script"
    fi
done
echo "[SUCCESS] Pipeline complete."
