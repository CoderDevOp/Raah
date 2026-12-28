"""Step 8: keep saved journeys in their own database file, saved_trips.db.

It is separate from planner.db, because build_db.py rebuilds that file.
"""
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime

from backend.config import SAVED_FILE


# ---------- OPEN THE DATABASE ----------
# Creates the table the first time.
def connect():
    db = sqlite3.connect(SAVED_FILE)
    db.execute("CREATE TABLE IF NOT EXISTS saved_trips (id TEXT PRIMARY KEY, key TEXT NOT NULL, "
               "saved_at TEXT NOT NULL, search TEXT NOT NULL, journey TEXT NOT NULL)")
    return db


# ---------- SAVE ----------
# The id and key are long random texts, so nobody can guess them.
def save_trip(search, journey):
    trip_id, key = secrets.token_urlsafe(12), secrets.token_urlsafe(24)
    with closing(connect()) as db, db:
        db.execute("INSERT INTO saved_trips VALUES (?, ?, ?, ?, ?)",
                   (trip_id, key, datetime.now().isoformat(timespec="minutes"),
                    json.dumps(search), json.dumps(journey)))
    return trip_id, key


# ---------- OPEN ----------
def load_trip(trip_id):
    with closing(connect()) as db:
        row = db.execute("SELECT saved_at, search, journey FROM saved_trips WHERE id = ?",
                         (trip_id,)).fetchone()
    return row and {"saved_at": row[0], "search": json.loads(row[1]), "journey": json.loads(row[2])}


# ---------- DELETE ----------
# Works only with the secret key given to the person who saved the journey.
def delete_trip(trip_id, key):
    with closing(connect()) as db, db:
        return db.execute("DELETE FROM saved_trips WHERE id = ? AND key = ?",
                          (trip_id, key)).rowcount == 1
