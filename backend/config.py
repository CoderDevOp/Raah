"""Where the project's files and folders are. Every other file asks here."""
from pathlib import Path

# ---------- FOLDERS ----------
ROOT = Path(__file__).parent.parent      # the journey-planner folder
DATA = ROOT / "data"                     # sample data (CSV files)
DATABASE = ROOT / "database"             # databases made by the app
FRONTEND = ROOT / "frontend"             # the web page
DATABASE.mkdir(exist_ok=True)

# ---------- DATABASE FILES ----------
DB_FILE = DATABASE / "planner.db"            # built from the CSV files
SAVED_FILE = DATABASE / "saved_trips.db"     # journeys saved by users
