#!/bin/bash

# ==============================================================================
# run_pipeline.sh
# Automates the execution of data pipeline scripts (00 to 07).
# Features: Environment checks, directory management, sequential execution,
# professional logging, color-coded feedback, and strict error handling.
# ==============================================================================

# ------------------------------------------------------------------------------
# 1. Configuration and Variables
# ------------------------------------------------------------------------------
LOG_DIR="logs"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
SERVER_NAME='(localdb)\MeshariServer' # SQL Server LocalDB instance

# Color codes for terminal output
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# List of scripts to execute in strict numerical order
SCRIPTS=(
    "00_load_products.py"
    "01_setup_schema.sql"
   # "02_generate_mock_data.py"
    "03_data_shield_etl.py"
    "04_upgrade_schema.sql"
    "05_rule_engine.py"
    "06_load_compliance_rules.py"
    "07_auto_inspection_pipeline.py"
)

# ------------------------------------------------------------------------------
# 2. Environment Check
# ------------------------------------------------------------------------------
echo -e "${BLUE}[INFO]${NC} Starting Environment Checks..."

# Check if python3 is installed
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}[FAILED]${NC} 'python3' is not installed or not found in PATH."
    echo -e "         Please make sure Python is installed and accessible as 'python3'."
    exit 1
fi
echo -e "${GREEN}[SUCCESS]${NC} python3 is installed."

# Check if sqlcmd is reachable (required for .sql files)
if ! command -v sqlcmd &> /dev/null; then
    echo -e "${YELLOW}[WARNING]${NC} 'sqlcmd' is not accessible in PATH. SQL scripts might fail."
fi

# ------------------------------------------------------------------------------
# 3. Directory Management
# ------------------------------------------------------------------------------
if [ ! -d "$LOG_DIR" ]; then
    echo -e "${BLUE}[INFO]${NC} Logs directory not found. Creating '${LOG_DIR}'..."
    mkdir -p "$LOG_DIR"
else
    echo -e "${GREEN}[SUCCESS]${NC} Logs directory '${LOG_DIR}' already exists."
fi

# ------------------------------------------------------------------------------
# 4. Pipeline Execution & Logging
# ------------------------------------------------------------------------------
echo -e "${BLUE}[INFO]${NC} Starting Pipeline Execution at $(date)..."
echo "----------------------------------------------------------------------"

for SCRIPT in "${SCRIPTS[@]}"; do
    # Check if the script file actually exists
    if [ ! -f "$SCRIPT" ]; then
        echo -e "${RED}[FAILED]${NC} Script file '$SCRIPT' not found! Aborting pipeline."
        exit 1
    fi

    # Extract base name (e.g., 01_setup_schema) for the log file
    BASENAME=$(basename "$SCRIPT" | cut -f 1 -d '.')
    LOG_FILE="${LOG_DIR}/${BASENAME}_${TIMESTAMP}.log"
    
    echo -e "${BLUE}[INFO]${NC} Running ${SCRIPT} ..."
    
    # Execute based on the file extension
    if [[ "$SCRIPT" == *.py ]]; then
        # Execute Python script, redirecting stdout and stderr securely
        python3 "$SCRIPT" > "$LOG_FILE" 2>&1
        EXIT_CODE=$?
    elif [[ "$SCRIPT" == *.sql ]]; then
        # Execute SQL script using sqlcmd natively
        sqlcmd -S "$SERVER_NAME" -E -i "$SCRIPT" > "$LOG_FILE" 2>&1
        EXIT_CODE=$?
    else
        echo -e "${RED}[FAILED]${NC} Unknown file type for '$SCRIPT'. Aborting pipeline."
        exit 1
    fi

    # --------------------------------------------------------------------------
    # 5. Strict Error Handling & User Feedback
    # --------------------------------------------------------------------------
    if [ $EXIT_CODE -eq 0 ]; then
        echo -e "${GREEN}[SUCCESS]${NC} ${SCRIPT} completed successfully. Log: ${LOG_FILE}"
    else
        echo -e "${RED}[FAILED]${NC} ${SCRIPT} failed with exit code ${EXIT_CODE}."
        echo -e "${RED}[ERROR]${NC} Please check the log file for details: ${LOG_FILE}"
        echo -e "${RED}[CRITICAL]${NC} Pipeline stopped to prevent cascading errors."
        exit 1
    fi
done

echo "----------------------------------------------------------------------"
echo -e "${GREEN}[SUCCESS]${NC} Complete pipeline executed successfully at $(date)."
exit 0
