import os
import subprocess
import sys
from threading import Event

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
TARGET_PATH = os.path.join(DATA_DIR, "inspections_raw.csv")
SCRIPTS = ("03_data_shield_etl.py", "05_rule_engine.py")


class CSVWatcherHandler(FileSystemEventHandler):
    def __init__(self):
        super().__init__()
        self.pending = Event()

    def on_any_event(self, event):
        if event.is_directory or event.event_type not in ("created", "modified", "moved"):
            return
        path = event.dest_path if event.event_type == "moved" else event.src_path
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(TARGET_PATH):
            self.pending.set()


def run_pipeline():
    for script in SCRIPTS:
        print(f"[WATCHER] Running {script} ...", flush=True)
        process = subprocess.run([sys.executable, os.path.join(BASE_DIR, script)])
        if process.returncode:
            print(f"[WATCHER] {script} failed. Pipeline halted for this update.")
            return
    print("[WATCHER] Inspection processing complete.")


def main():
    if not os.path.isfile(TARGET_PATH):
        sys.exit(f"Target file {TARGET_PATH} does not exist.")

    handler = CSVWatcherHandler()
    observer = Observer()
    observer.schedule(handler, path=DATA_DIR, recursive=False)
    print(f"Monitoring {TARGET_PATH}. Press Ctrl+C to stop.")
    observer.start()
    try:
        while True:
            if handler.pending.wait(timeout=1):
                # Wait for a quiet interval. Events during processing queue another pass.
                handler.pending.clear()
                while handler.pending.wait(timeout=1):
                    handler.pending.clear()
                run_pipeline()
    except KeyboardInterrupt:
        print("Watcher stopped.")
    finally:
        observer.stop()
        observer.join()


if __name__ == "__main__":
    main()
