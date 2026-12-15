"""Compost Tracker: a small Flask app for logging household compost.

Features: add / view / search / sort entries (SQLite), a weight-over-time graph
(Matplotlib), nearby compost sites (Google Places API), and hourly reminder
notifications from a background thread.
"""

import datetime
import io
import math
import os
import sqlite3
import threading
from collections import deque
from contextlib import closing

import requests
from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from matplotlib.figure import Figure

DB_FILE = os.environ.get("COMPOST_DB", "compost_log.db")
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
PLACES_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
NOTIFY_INTERVAL_SECONDS = 60 * 60  # one reminder per hour

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-only-change-me")


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

def get_connection():
    return sqlite3.connect(DB_FILE)


def initialize_db():
    """Create the compost_log table if it doesn't exist."""
    with closing(get_connection()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS compost_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item TEXT NOT NULL,
                weight REAL NOT NULL,
                date TEXT NOT NULL
            )
            """
        )


# --------------------------------------------------------------------------
# Compost log features
# --------------------------------------------------------------------------

class CompostLog:
    # Only these ORDER BY clauses are ever used, so user input never reaches SQL.
    SORT_ORDERS = {
        "date": "date DESC, id DESC",
        "weight": "weight DESC, id DESC",
    }

    @staticmethod
    def add_entry(item, weight):
        """Validate and insert an entry. Raises ValueError on bad input."""
        item = (item or "").strip()
        if not item:
            raise ValueError("Please enter an item name.")
        try:
            weight = float(weight)
        except (TypeError, ValueError):
            raise ValueError("Weight must be a number.") from None
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError("Weight must be greater than 0.")

        date = datetime.date.today().isoformat()
        with closing(get_connection()) as conn, conn:
            conn.execute(
                "INSERT INTO compost_log (item, weight, date) VALUES (?, ?, ?)",
                (item, weight, date),
            )
        return f"Added {item} ({weight:g} kg) to the compost log."

    @staticmethod
    def view_log(sort_by="date"):
        """Return all entries as (id, item, weight, date), newest or heaviest first."""
        order = CompostLog.SORT_ORDERS.get(sort_by, CompostLog.SORT_ORDERS["date"])
        with closing(get_connection()) as conn:
            return conn.execute(
                f"SELECT id, item, weight, date FROM compost_log ORDER BY {order}"
            ).fetchall()

    @staticmethod
    def search_log(query):
        """Case-insensitive substring search on the item name."""
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with closing(get_connection()) as conn:
            return conn.execute(
                "SELECT id, item, weight, date FROM compost_log "
                "WHERE item LIKE ? ESCAPE '\\' ORDER BY date DESC, id DESC",
                (f"%{escaped}%",),
            ).fetchall()

    @staticmethod
    def daily_totals():
        """Total weight per day, oldest first (used for the graph)."""
        with closing(get_connection()) as conn:
            return conn.execute(
                "SELECT date, SUM(weight) FROM compost_log "
                "GROUP BY date ORDER BY date ASC"
            ).fetchall()


# --------------------------------------------------------------------------
# Google Places: nearby compost sites
# --------------------------------------------------------------------------

class CompostResources:
    @staticmethod
    def get_nearby_compost_sites(location="New York"):
        """Return (sites, error). `sites` is a list of (name, address) tuples."""
        if not GOOGLE_MAPS_API_KEY:
            return [], "No Google Maps API key is set (see the README)."
        try:
            response = requests.get(
                PLACES_URL,
                params={
                    "query": f"compost site near {location}",
                    "key": GOOGLE_MAPS_API_KEY,
                },
                timeout=10,
            )
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError):
            return [], "Could not reach the Google Maps API. Please try again."

        status = data.get("status")
        if status not in ("OK", "ZERO_RESULTS"):
            return [], data.get("error_message") or f"Google Maps API error: {status}"
        sites = [
            (place.get("name", "Unknown"), place.get("formatted_address", ""))
            for place in data.get("results", [])
        ]
        return sites, None


# --------------------------------------------------------------------------
# Background notifications
# --------------------------------------------------------------------------

class NotificationSystem:
    def __init__(self, max_items=20):
        self._notifications = deque(maxlen=max_items)
        self._lock = threading.Lock()  # the web thread and notifier thread both use this

    def add_notification(self, message):
        stamp = datetime.datetime.now().strftime("%H:%M")
        with self._lock:
            self._notifications.appendleft(f"[{stamp}] {message}")

    def view_notifications(self):
        with self._lock:
            return list(self._notifications)


notification_system = NotificationSystem()
stop_notifier = threading.Event()


def background_notifier():
    """Add a reminder every NOTIFY_INTERVAL_SECONDS until stop_notifier is set."""
    while not stop_notifier.wait(NOTIFY_INTERVAL_SECONDS):
        notification_system.add_notification("Reminder: check your compost log!")


def start_notifier():
    thread = threading.Thread(target=background_notifier, daemon=True)
    thread.start()
    return thread


# --------------------------------------------------------------------------
# Data visualization
# --------------------------------------------------------------------------

class CompostGraph:
    @staticmethod
    def render_png():
        """Return PNG bytes of compost weight per day, or None if there is no data."""
        rows = CompostLog.daily_totals()
        if not rows:
            return None
        dates = [row[0] for row in rows]
        totals = [row[1] for row in rows]

        # Figure (not pyplot) is safe to use inside a web server.
        fig = Figure(figsize=(8, 5))
        ax = fig.subplots()
        ax.plot(dates, totals, marker="o", linestyle="-", color="green")
        ax.set_xlabel("Date")
        ax.set_ylabel("Weight (kg)")
        ax.set_title("Compost Weight Trends")
        ax.tick_params(axis="x", rotation=45)
        ax.grid(True)
        fig.tight_layout()

        buffer = io.BytesIO()
        fig.savefig(buffer, format="png")
        return buffer.getvalue()


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def home():
    sort_by = request.args.get("sort", "date")
    if sort_by not in CompostLog.SORT_ORDERS:
        sort_by = "date"
    return render_template(
        "index.html",
        logs=CompostLog.view_log(sort_by),
        sort_by=sort_by,
        notifications=notification_system.view_notifications(),
    )


@app.route("/add", methods=["POST"])
def add_entry():
    item = request.form.get("item", "")
    weight = request.form.get("weight", "")
    try:
        message = CompostLog.add_entry(item, weight)
    except ValueError as error:
        flash(str(error), "error")
    else:
        flash(message, "success")
        notification_system.add_notification(f"New log added: {item.strip()} ({weight} kg)")
    return redirect(url_for("home"))


@app.route("/search", methods=["POST"])
def search_log():
    query = request.form.get("query", "").strip()
    results = CompostLog.search_log(query) if query else []
    return render_template("search.html", query=query, results=results)


@app.route("/graph.png")
def graph_png():
    png = CompostGraph.render_png()
    if png is None:
        abort(404)
    return Response(png, mimetype="image/png")


@app.route("/resources")
def compost_sites():
    location = request.args.get("location", "").strip()[:100] or "New York"
    sites, error = CompostResources.get_nearby_compost_sites(location)
    return render_template("resources.html", sites=sites, error=error, location=location)


initialize_db()

if __name__ == "__main__":
    start_notifier()
    # The reloader would start the notifier thread twice, so it stays off.
       app.run(
        port=int(os.environ.get("PORT", 5001)),
        debug=os.environ.get("FLASK_DEBUG") == "1",
        use_reloader=False,
    )