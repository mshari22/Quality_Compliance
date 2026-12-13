
import os
import sys
import time
import subprocess
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
TARGET_FILE = "inspections_raw.csv"
TARGET_PATH = os.path.join(DATA_DIR, TARGET_FILE)


ETL_SCRIPT = os.path.join(BASE_DIR, "03_data_shield_etl.py")
RULE_ENGINE_SCRIPT = os.path.join(BASE_DIR, "05_rule_engine.py")

class CSVWatcherHandler(FileSystemEventHandler):
    def __init__(self):
        super().__init__()
        self.last_trigger = 0

    def on_modified(self, event):

        if event.is_directory or not event.src_path.endswith(TARGET_FILE):
            return

        current_time = time.time()

        if current_time - self.last_trigger < 5:
            return

        self.last_trigger = current_time

        print("\n" + "="*60)
        print("⚡ New record detected! Starting auto-inspection pipeline...")
        print("="*60 + "\n")

        print("--> Running 03_data_shield_etl.py ...")
        proc1 = subprocess.run([sys.executable, ETL_SCRIPT])
        if proc1.returncode != 0:
            print("❌ Pipeline halted: 03_data_shield_etl.py failed.")
            return

        print("\n--> Running 05_rule_engine.py ...")
        proc2 = subprocess.run([sys.executable, RULE_ENGINE_SCRIPT])
        if proc2.returncode != 0:
            print("❌ Pipeline halted: 05_rule_engine.py failed.")
            return

        print("\n✅ Auto-inspection pipeline completed successfully. Waiting for new data...\n")

def main():
    if not os.path.exists(TARGET_PATH):
        print(f"Error: Target file {TARGET_PATH} does not exist.")
        sys.exit(1)

    event_handler = CSVWatcherHandler()
    observer = Observer()
    observer.schedule(event_handler, path=DATA_DIR, recursive=False)

    print(f"Started Event-Driven Pipeline Watcher.")
    print(f"Monitoring changes to: {TARGET_PATH}")
    print("Press Ctrl+C to stop.\n")

    observer.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
        print("\nWatcher stopped.")
    observer.join()

if __name__ == "__main__":
    main()
