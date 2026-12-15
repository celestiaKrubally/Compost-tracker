# Compost Tracker

A small Flask web app for logging household compost. Add entries, search and sort them, see your compost weight over time, find nearby compost sites, and get hourly reminders to log.

## Features

- **Log entries:** record an item and its weight in kg. The date is added automatically. Input is validated (item required, weight must be a positive number).
- **View, sort, and search:** sort by date or weight, and search by item name (case-insensitive).
- **Trend graph:** a Matplotlib chart of total compost weight per day, rendered on the server as a PNG.
- **Nearby compost sites:** looks up sites for a location with the Google Places API.
- **Background reminders:** a daemon thread adds a "check your compost log" notification every hour.

## Tech stack

Python 3, Flask, SQLite (`sqlite3`), Matplotlib, `requests`, Jinja2 templates.

## Getting started

```bash
# 1. Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. (Optional) enable the compost-sites page
export GOOGLE_MAPS_API_KEY="your-key-here"

# 4. Run the app
python app.py
```

Then open http://127.0.0.1:5000. The SQLite database (`compost_log.db`) is created automatically on first run.

### Configuration

| Environment variable | Purpose | Default |
| --- | --- | --- |
| `GOOGLE_MAPS_API_KEY` | Enables the nearby compost sites page | none (page shows a message) |
| `FLASK_SECRET_KEY` | Signs session cookies used for flash messages | a development-only value; set your own for any real deployment |
| `COMPOST_DB` | Path to the SQLite file | `compost_log.db` |
| `FLASK_DEBUG` | Set to `1` for debug mode | off |

Never commit your API key. Keep it in an environment variable, as above.

The compost sites page uses the Places Text Search endpoint. Depending on when your Google Cloud project was created, you may need to enable the Places API for your key, or move the call to the newer Places API.

## Project structure

```
compost-tracker/
├── app.py              # routes, database access, graph, notifications
├── requirements.txt
├── compost_log.db      # created on first run
└── templates/
    ├── index.html      # log, add form, search, graph, notifications
    ├── search.html     # search results
    └── resources.html  # nearby compost sites
```

## Routes

| Route | Method | What it does |
| --- | --- | --- |
| `/` | GET | Shows the log, add form, graph, and notifications. `?sort=date` or `?sort=weight` |
| `/add` | POST | Validates and saves a new entry |
| `/search` | POST | Searches entries by item name |
| `/graph.png` | GET | Returns the weight-per-day chart as a PNG |
| `/resources` | GET | Lists compost sites near `?location=` (default New York) |

## Design notes

- **Parameterized SQL.** Every query that includes user input uses `?` placeholders. The sort options come from a fixed whitelist, so user input never becomes part of the SQL text.
- **Safe graphing in a web server.** The chart uses Matplotlib's `Figure` object instead of `pyplot`, which avoids global state and `plt.show()` blocking inside a request.
- **Thread-safe notifications.** The web server and the reminder thread share one list, so access is guarded by a lock. The list keeps only the 20 most recent items.
- **Failure handling.** Bad form input and Google API errors (missing key, network failure, API errors) show a message instead of crashing.

## Known limitations and next steps

- No user accounts: everyone who opens the app shares one log.
- Entries cannot be edited or deleted yet.
- Notifications are in memory only, so they reset when the app restarts.
- The reminder thread only runs with `python app.py`, not with `flask run`.
- The location for compost sites is typed in manually rather than detected.
