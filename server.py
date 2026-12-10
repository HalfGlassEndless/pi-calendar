#!/usr/bin/env python3
"""Pi Calendar - a self-hosted calendar, to-do list, notes and reminders.

No dependencies beyond the Python 3 standard library.
Run:  python3 server.py              (listens on 0.0.0.0:8081)
      PI_CAL_PORT=9000 python3 server.py
Everything is saved in pi-calendar.db (an SQLite database) next to this file,
with a daily copy kept in backups/ for 30 days. Uploaded files live in files/.
"""
import base64
import errno
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time as clock
import uuid
import zipfile
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

try:
    import webpush        # phone notifications; needs python3-cryptography
except ImportError:
    webpush = None
try:                      # pictures' thumbnails in Files; needs python3-pil
    from PIL import Image as PILImage, ImageOps
except ImportError:
    PILImage = None
try:                      # Face ID for the Private folder needs it too
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
except ImportError:
    ec = None

BASE = Path(__file__).resolve().parent
DB_FILE = Path(os.environ.get("PI_CAL_DB", BASE / "pi-calendar.db"))
BACKUP_DIR = Path(os.environ.get("PI_CAL_BACKUPS", BASE / "backups"))
# If backups go to a removable drive, name where it's mounted (e.g. /mnt/usbdrive)
# so a missing drive skips the backup instead of filling the SD card.
BACKUP_DRIVE = os.environ.get("PI_CAL_BACKUP_DRIVE", "")
BACKUP_DAYS = 30
# Where reminders lived before the database. Read once, on first start.
OLD_DATA_FILE = Path(os.environ.get("PI_CAL_DATA", BASE / "data.json"))
HOST = os.environ.get("PI_CAL_HOST", "0.0.0.0")
PORT = int(os.environ.get("PI_CAL_PORT", "8081"))
PUSH_KEY_FILE = Path(os.environ.get("PI_CAL_PUSH_KEY", BASE / "push-key.pem"))
# Set to 0 once phone notifications work, so the phone's Calendar app
# doesn't alert a second time for the same thing.
FEED_ALARMS = os.environ.get("PI_CAL_FEED_ALARMS", "1") != "0"

# The Files tab: where uploaded files and folders are kept.
FILES_DIR = Path(os.environ.get("PI_CAL_FILES", BASE / "files"))
# If that folder is on a removable or locked drive, name where the drive is
# mounted (e.g. /mnt/usbdrive) so files never land on the SD card by mistake
# while the drive is locked.
FILES_DRIVE = os.environ.get("PI_CAL_FILES_DRIVE", "")
# Optional second place: if set, everyone except the person who set Pi
# Calendar up keeps their files here instead (and so does the Shared folder),
# e.g. on the thumb drive, leaving the main drive to its owner.
OTHERS_DIR = os.environ.get("PI_CAL_OTHERS_FILES", "")
OTHERS_DRIVE = os.environ.get("PI_CAL_OTHERS_FILES_DRIVE", "")
KEEP_FREE = 200 * 1024 * 1024       # never fill the drive to the very last byte
CHUNK = 1024 * 1024                 # files are copied a megabyte at a time
UPLOAD_PREFIX = ".upload-"          # hidden name a file has while it's arriving
# Thumbnails for the Files tab: made on first view and kept in a hidden
# ".thumbs" folder next to the files (so a locked Private folder's previews
# stay inside it, on the same drive). Videos need ffmpeg on the server.
THUMB_FOLDER = ".thumbs"
THUMB_SIZE = 400
THUMB_PICTURES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
THUMB_VIDEOS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
FFMPEG = shutil.which("ffmpeg")
THUMB_SLOTS = threading.BoundedSemaphore(2)     # a Pi makes two at a time, at most
# The locked folder at the top of Files, and how long it stays open
# after you last touched it.
PRIVATE_NAME = "Private"
PRIVATE_IDLE = 5 * 60
PRIVATE_COOKIE = "pi_cal_private"
# The folder at the top of Files that everyone with an account can see.
SHARED_NAME = "Shared"
# Each person's own wallpaper photo is kept here (one small file each).
WALLPAPER_DIR = Path(os.environ.get("PI_CAL_WALLPAPERS", BASE / "wallpapers"))
WALLPAPER_LIMIT = 12 * 1024 * 1024
LOGIN_COOKIE = "pi_cal_login"
LOGIN_DAYS = 400                    # how long a device stays signed in

REPEATS = {"none", "daily", "weekly", "monthly", "yearly"}
# Minutes before the start (or due time) to alert: at the time, 5 min ... 1 week.
ALERTS = {0, 5, 10, 15, 30, 60, 120, 1440, 2880, 10080}
COLORS = {"green", "blue", "purple", "pink", "orange", "gray"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# All-day events, and tasks with a date but no time, alert counting back from 9 AM.
ALL_DAY_TIME = time(9, 0)
# Important tasks that are overdue nag this often, but only during waking hours.
NAG_MINUTES = 15
NAG_HOURS = (8, 22)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id       TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    note     TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    date     TEXT NOT NULL,
    end_date TEXT NOT NULL DEFAULT '',
    all_day  INTEGER NOT NULL DEFAULT 0,
    time     TEXT NOT NULL DEFAULT '',
    end_time TEXT NOT NULL DEFAULT '',
    repeat   TEXT NOT NULL DEFAULT 'none',
    every    INTEGER NOT NULL DEFAULT 1,
    days     TEXT NOT NULL DEFAULT '[]',
    alerts   TEXT NOT NULL DEFAULT '[]',
    color    TEXT NOT NULL DEFAULT 'green',
    tags     TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS tasks (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    list       TEXT NOT NULL DEFAULT 'Inbox',
    due_date   TEXT NOT NULL DEFAULT '',
    due_time   TEXT NOT NULL DEFAULT '',
    alerts     TEXT NOT NULL DEFAULT '[]',
    important  INTEGER NOT NULL DEFAULT 0,
    done       INTEGER NOT NULL DEFAULT 0,
    done_at    TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',
    pinned     INTEGER NOT NULL DEFAULT 0,
    tags       TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checklists (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    items      TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    password   TEXT NOT NULL,
    key        TEXT NOT NULL,
    admin      INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logins (
    token      TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS passkeys (
    id         TEXT PRIMARY KEY,
    public_key TEXT NOT NULL,
    rp_id      TEXT NOT NULL,
    device     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint   TEXT PRIMARY KEY,
    p256dh     TEXT NOT NULL,
    auth       TEXT NOT NULL,
    device     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

# Columns added after the first version of a table. Databases made before
# they existed get them added on start-up (see upgrade_database).
ADDED_COLUMNS = {
    "events": {"location": "TEXT NOT NULL DEFAULT ''", "end_date": "TEXT NOT NULL DEFAULT ''",
               "all_day": "INTEGER NOT NULL DEFAULT 0", "every": "INTEGER NOT NULL DEFAULT 1",
               "alerts": "TEXT NOT NULL DEFAULT '[]'", "tags": "TEXT NOT NULL DEFAULT '[]'"},
    "tasks": {"alerts": "TEXT NOT NULL DEFAULT '[]'", "tags": "TEXT NOT NULL DEFAULT '[]'"},
    "notes": {"tags": "TEXT NOT NULL DEFAULT '[]'"},
    "passkeys": {"user_id": "TEXT NOT NULL DEFAULT ''"},
    "push_subscriptions": {"user_id": "TEXT NOT NULL DEFAULT ''"},
}
# Who made each thing, and whether everyone can see it.
for _table in ("events", "tasks", "notes", "checklists"):
    ADDED_COLUMNS.setdefault(_table, {}).update(
        owner="TEXT NOT NULL DEFAULT ''", shared="INTEGER NOT NULL DEFAULT 0")


def new_id():
    return uuid.uuid4().hex[:12]


def now_text():
    return datetime.now().isoformat(timespec="seconds")


def query(sql, params=()):
    """Run one SQL statement and return the rows as dicts. Each call opens
    its own connection, so requests from the phone and laptop never clash."""
    with closing(sqlite3.connect(DB_FILE, timeout=10)) as conn, conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params)]


# ---------- Checking what the page sends ----------

class Invalid(Exception):
    """Raised with a friendly message when something sent in doesn't make sense."""


def clean_date(value, message, required=False):
    value = str(value or "")
    if (value or required) and not DATE_RE.match(value):
        raise Invalid(message)
    return value


def clean_time(value, message, required=False):
    value = str(value or "")
    if (value or required) and not TIME_RE.match(value):
        raise Invalid(message)
    return value


def clean_bool(value):
    if not isinstance(value, bool):
        raise Invalid("Bad request")
    return value


def clean_alerts(value):
    if not isinstance(value, list) or len(value) > 6 or \
            any(isinstance(a, bool) or a not in ALERTS for a in value):
        raise Invalid("Pick alert times from the list.")
    return sorted(set(value))


def clean_tags(value):
    """Tags like ["work", "union"]: no #, no commas, no duplicates."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        raise Invalid("Bad request")
    tags, seen = [], set()
    for tag in value:
        tag = str(tag).strip().lstrip("#").strip()[:30]
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags[:10]


# ---------- Events: things that happen at a time ----------

def clean_event(body):
    title = str(body.get("title", "")).strip()
    if not title:
        raise Invalid("Give the event a title.")
    start = clean_date(body.get("date"), "Date must look like 2026-11-03.", required=True)
    end_date = clean_date(body.get("end_date"), "End date must look like 2026-11-03.")
    if end_date and end_date < start:
        raise Invalid("The end date is before the start date.")
    if end_date == start:
        end_date = ""
    all_day = clean_bool(body.get("all_day", False))
    if all_day:
        start_time = end_time = ""
    else:
        start_time = clean_time(body.get("time"), "Pick a start time, or tick All day.", required=True)
        end_time = clean_time(body.get("end"), "End time must look like 18:00.")
        if end_date and not end_time:
            raise Invalid("Add an end time for an event that runs over several days.")
        # "17:00" < "18:00" works as text because the times are zero-padded.
        if end_time and not end_date and end_time <= start_time:
            raise Invalid("End time must be after the start time.")

    repeat = body.get("repeat", "none")
    if repeat not in REPEATS:
        raise Invalid("Pick how it repeats from the list.")
    every = body.get("every", 1)
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 52:
        raise Invalid("Repeat every 1 to 52.")
    days = body.get("days", [])
    # Days of the week: 0 = Sunday ... 6 = Saturday.
    if repeat == "weekly":
        if not isinstance(days, list) or not days or \
                not all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in days):
            raise Invalid("Pick at least one day of the week.")
        days = sorted(set(days))
    else:
        days = []
    if repeat == "none":
        every = 1

    color = body.get("color", "green")
    if color not in COLORS:
        raise Invalid("Pick a color from the list.")

    return {"title": title[:200], "note": str(body.get("note", "")).strip()[:5000],
            "location": str(body.get("location", "")).strip()[:200],
            "date": start, "end_date": end_date, "all_day": all_day,
            "time": start_time, "end": end_time, "repeat": repeat, "every": every,
            "days": days, "alerts": clean_alerts(body.get("alerts", [])),
            "color": color, "tags": clean_tags(body.get("tags", []))}


def event_to_row(event):
    row = {**event, "end_time": event["end"], "all_day": int(event["all_day"]),
           "days": json.dumps(event["days"]), "alerts": json.dumps(event["alerts"]),
           "tags": json.dumps(event["tags"])}
    del row["end"]
    return row


def event_from_row(row):
    event = {key: row[key] for key in ("id", "title", "note", "location", "date", "end_date",
                                       "time", "repeat", "every", "color")}
    event.update(end=row["end_time"], all_day=bool(row["all_day"]),
                 days=json.loads(row["days"]), alerts=json.loads(row["alerts"]),
                 tags=json.loads(row["tags"]))
    return event


# ---------- Tasks: things to get done ----------

def clean_task(body):
    title = str(body.get("title", "")).strip()
    if not title:
        raise Invalid("Give the task a title.")
    due_date = clean_date(body.get("due_date"), "Due date must look like 2026-11-03.")
    due_time = clean_time(body.get("due_time"), "Due time must look like 17:00.")
    if due_time and not due_date:
        raise Invalid("Pick a due date to go with the time.")
    alerts = clean_alerts(body.get("alerts", []))
    task_list = str(body.get("list") or "Inbox").strip() or "Inbox"
    return {"title": title[:200], "note": str(body.get("note", "")).strip()[:5000],
            "list": task_list[:50], "due_date": due_date, "due_time": due_time,
            # Nothing to count back from without a due date
            "alerts": alerts if due_date else [],
            "important": clean_bool(body.get("important", False)),
            "done": clean_bool(body.get("done", False)),
            "tags": clean_tags(body.get("tags", []))}


def task_to_row(task):
    return {**task, "important": int(task["important"]), "done": int(task["done"]),
            "alerts": json.dumps(task["alerts"]), "tags": json.dumps(task["tags"])}


def task_from_row(row):
    task = {key: row[key] for key in ("id", "title", "note", "list", "due_date", "due_time",
                                      "done_at", "created_at")}
    task.update(important=bool(row["important"]), done=bool(row["done"]),
                alerts=json.loads(row["alerts"]), tags=json.loads(row["tags"]))
    return task


def stamp_task(task, old):
    """Remember when a task was created and ticked off (forgotten if un-ticked)."""
    task["created_at"] = old["created_at"] if old else now_text()
    if task["done"] and not (old and old["done"]):
        task["done_at"] = now_text()
    else:
        task["done_at"] = old["done_at"] if task["done"] and old else ""


# ---------- Notes: anything you'd write in a notebook ----------

def clean_note(body):
    title = str(body.get("title", "")).strip()
    text = str(body.get("body", "")).rstrip()
    if not title and not text.strip():
        raise Invalid("Write something first.")
    return {"title": title[:200], "body": text[:50000],
            "pinned": clean_bool(body.get("pinned", False)),
            "tags": clean_tags(body.get("tags", []))}


def note_to_row(note):
    return {**note, "pinned": int(note["pinned"]), "tags": json.dumps(note["tags"])}


def note_from_row(row):
    note = {key: row[key] for key in ("id", "title", "body", "created_at", "updated_at")}
    note.update(pinned=bool(row["pinned"]), tags=json.loads(row["tags"]))
    return note


# ---------- Checklists: reusable lists like groceries or packing ----------

def clean_checklist(body):
    title = str(body.get("title", "")).strip()
    items = body.get("items", [])
    if not title:
        raise Invalid("Give the list a name.")
    def clean_items(items, limit, nested):
        if not isinstance(items, list) or len(items) > limit:
            raise Invalid("Bad request")
        cleaned = []
        for item in items:
            if not isinstance(item, dict):
                raise Invalid("Bad request")
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            entry = {"text": text[:200], "checked": clean_bool(item.get("checked", False))}
            # An item can hold its own short list one level down,
            # like "Costco" with "cat food" and "candy" under it.
            if nested and item.get("subs"):
                subs = clean_items(item["subs"], 200, False)
                if subs:
                    entry["subs"] = subs
            cleaned.append(entry)
        return cleaned

    return {"title": title[:100], "items": clean_items(items, 500, True)}


def checklist_to_row(checklist):
    return {**checklist, "items": json.dumps(checklist["items"])}


def checklist_from_row(row):
    return {**row, "items": json.loads(row["items"])}


def stamp_created_updated(item, old):
    item["created_at"] = old["created_at"] if old else now_text()
    item["updated_at"] = now_text()


def no_stamps(item, old):
    pass


# Each kind of item: its table, how to check it, how it's stored, and
# which dates the server fills in itself.
KINDS = {
    "events": ("events", clean_event, event_to_row, event_from_row, no_stamps),
    "tasks": ("tasks", clean_task, task_to_row, task_from_row, stamp_task),
    "notes": ("notes", clean_note, note_to_row, note_from_row, stamp_created_updated),
    "checklists": ("checklists", clean_checklist, checklist_to_row, checklist_from_row,
                   stamp_created_updated),
}


def with_owner(item, row):
    item.update(owner=row["owner"], shared=bool(row["shared"]))
    return item


def list_items(kind, user_id=None):
    """Everything one person can see: their own things plus shared ones."""
    table, _, _, from_row, _ = KINDS[kind]
    rows = query(f"SELECT * FROM {table} WHERE owner = ? OR shared = 1 ORDER BY rowid",
                 (user_id or my_id(),))
    return [with_owner(from_row(row), row) for row in rows]


def get_item(kind, item_id):
    table, _, _, from_row, _ = KINDS[kind]
    rows = query(f"SELECT * FROM {table} WHERE id = ? AND (owner = ? OR shared = 1)",
                 (item_id, my_id()))
    return with_owner(from_row(rows[0]), rows[0]) if rows else None


def save_item(kind, item, insert):
    table, _, to_row, _, _ = KINDS[kind]
    row = to_row(item)
    names = list(row)
    if insert:
        query(f"INSERT INTO {table} ({', '.join(names)}) "
              f"VALUES ({', '.join('?' for _ in names)})", [row[n] for n in names])
    else:
        names.remove("id")
        query(f"UPDATE {table} SET {', '.join(f'{n} = ?' for n in names)} WHERE id = ?",
              [row[n] for n in names] + [row["id"]])


class FilesError(Invalid):
    """Something about a file or folder went wrong; `status` is the web error code."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------- People: accounts and signing in ----------
#
# Each person signs in once per device and stays signed in (a cookie holds a
# random token; the Pi keeps the list in the `logins` table). Things that
# can't sign in - the phone's calendar subscription, the lock screen widget,
# the laptop pop-ups - use the person's key in the address instead.

REQUEST = threading.local()     # .user: who this request is from; .unlocked: is Private open?
FAILS = {}                      # wrong passwords in a row, per person
GUARD_LOCK = threading.Lock()


def me():
    return getattr(REQUEST, "user", None)


def my_id():
    return me()["id"]


def wait_seconds(what):
    """After 5 wrong passwords in a row you have to wait: 30 seconds, then
    1 minute, 2, 4 ... up to 15 minutes."""
    left = FAILS.get(what, {}).get("until", 0) - clock.time()
    return int(left) + 1 if left > 0 else 0


def guarded(what, is_right):
    """Run a password check, counting wrong tries and making people wait."""
    with GUARD_LOCK:
        wait = wait_seconds(what)
        if wait:
            raise FilesError(f"Too many wrong tries. Wait {wait} seconds.", 429)
        if is_right():
            FAILS.pop(what, None)
            return
        fails = FAILS.setdefault(what, {"count": 0, "until": 0.0})
        fails["count"] += 1
        if fails["count"] >= 5:
            fails["until"] = clock.time() + min(30 * 2 ** (fails["count"] - 5), 900)
    raise FilesError("Wrong password.", 403)


def hash_password(password, salt=None):
    """Only a scrambled form of a password is kept (scrypt: slow on
    purpose, so guessing from a stolen copy of the database is hopeless)."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def password_is(saved, password):
    if not saved or not isinstance(password, str):
        return False
    salt = bytes.fromhex(saved.split("$")[1])
    return hmac.compare_digest(hash_password(password, salt), saved)


def clean_password(password):
    if not isinstance(password, str) or len(password) < 8:
        raise FilesError("Use at least 8 characters.")
    if len(password) > 200:
        raise FilesError("That password is too long.")
    return password


def clean_user_name(name):
    """A person's name is also the name of their folder on the drive."""
    name = clean_name(name)
    if len(name) > 30 or name.lower() in (SHARED_NAME.lower(), PRIVATE_NAME.lower()):
        raise FilesError("Pick a different name (30 letters at most).")
    return name


def people():
    return [{"id": u["id"], "name": u["name"], "admin": bool(u["admin"])}
            for u in query("SELECT * FROM users ORDER BY created_at")]


def add_user(name, password, admin=False):
    name, password = clean_user_name(name), clean_password(password)
    if query("SELECT 1 FROM users WHERE lower(name) = lower(?)", (name,)):
        raise FilesError("Someone already has that name.", 409)
    user = {"id": new_id(), "name": name, "password": hash_password(password),
            "key": secrets.token_urlsafe(24), "admin": int(admin), "created_at": now_text()}
    query("INSERT INTO users (id, name, password, key, admin, created_at) VALUES (?, ?, ?, ?, ?, ?)",
          list(user.values()))
    # New people get the welcome tour after they first sign in; people from
    # before the tour existed don't (their prefs have no "welcome").
    query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
          (f"prefs:{user['id']}", json.dumps({"welcome": True})))
    return user


def first_account(name, password):
    """The very first account. Everything made before accounts existed
    (events, tasks, notes, lists, Private, phones' notifications) becomes theirs."""
    with FILES_LOCK:
        if people():
            raise FilesError("Someone has already set Pi Calendar up. Sign in instead.", 409)
        user = add_user(name, password, admin=True)
    for table in ("events", "tasks", "notes", "checklists", "passkeys", "push_subscriptions"):
        column = "owner" if table in KINDS else "user_id"
        query(f"UPDATE {table} SET {column} = ? WHERE {column} = ''", (user["id"],))
    query("UPDATE settings SET key = ? WHERE key = 'private_password'",
          (f"private_password:{user['id']}",))
    return user


def sign_in(name, password):
    rows = query("SELECT * FROM users WHERE lower(name) = lower(?)", (str(name or "").strip(),))
    guarded(f"login:{str(name).strip().lower()[:30]}",
            lambda: bool(rows) and password_is(rows[0]["password"], password))
    return rows[0]


def new_login(user):
    token = secrets.token_urlsafe(32)
    query("INSERT INTO logins (token, user_id, created_at) VALUES (?, ?, ?)",
          (token, user["id"], now_text()))
    return token


def user_for_login(token):
    rows = token and query("SELECT users.* FROM logins JOIN users ON users.id = logins.user_id "
                           "WHERE logins.token = ?", (token,))
    return rows[0] if rows else None


def user_for_key(key):
    rows = key and query("SELECT * FROM users WHERE key = ?", (key,))
    return rows[0] if rows else None


def set_account_password(user_id, new):
    """Change a password; every device signed in as them has to sign in again."""
    query("UPDATE users SET password = ? WHERE id = ?", (hash_password(clean_password(new)), user_id))
    query("DELETE FROM logins WHERE user_id = ?", (user_id,))


# ----- How it looks: each person's theme and wallpaper -----

PICTURE_KINDS = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}


def get_prefs():
    prefs = {"theme": "auto", "wallpaper": "none", "strength": 50, "photo": "", "photo_type": "",
             "holidays": True, "pagan": False, "welcome": False}
    try:
        prefs.update(json.loads(get_setting(f"prefs:{my_id()}") or "{}"))
    except ValueError:
        pass
    return prefs


def save_prefs(changes):
    prefs = get_prefs()
    if isinstance(changes.get("theme"), str):
        prefs["theme"] = changes["theme"][:20]
    if isinstance(changes.get("wallpaper"), str):
        prefs["wallpaper"] = changes["wallpaper"][:40]
    strength = changes.get("strength")
    if isinstance(strength, (int, float)) and not isinstance(strength, bool):
        prefs["strength"] = max(0, min(100, int(strength)))
    # Show the built-in holidays? Still to see the welcome tour?
    for key in ("holidays", "pagan", "welcome"):
        if isinstance(changes.get(key), bool):
            prefs[key] = changes[key]
    for key in ("photo", "photo_type"):               # set only by save_wallpaper
        if key in changes.get("_photo", {}):
            prefs[key] = changes["_photo"][key]
    query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
          (f"prefs:{my_id()}", json.dumps(prefs)))
    return prefs


def save_wallpaper(data):
    """Keep a photo as this person's wallpaper (replacing their last one)."""
    kind = next((k for start, k in PICTURE_KINDS.items() if data.startswith(start)), None)
    if not kind:
        raise FilesError("That isn't a picture Pi Calendar can use (JPEG, PNG or WebP).")
    WALLPAPER_DIR.mkdir(parents=True, exist_ok=True)
    (WALLPAPER_DIR / my_id()).write_bytes(data)
    # The stamp changes the picture's address, so browsers fetch the new one.
    return save_prefs({"wallpaper": "photo", "_photo": {"photo": new_id(), "photo_type": kind}})


def need_admin():
    if not me()["admin"]:
        raise FilesError("Only the person who set Pi Calendar up can do that.", 403)


# ---------- Private: the locked folder ----------
#
# Everything under Files/Private needs the password (or Face ID) first.
# The check happens here on the Pi, in find_path, so a locked file can't be
# listed, opened, downloaded, moved or deleted by any route. Unlocking gives
# the browser a random ticket (a cookie); the Pi forgets tickets that go
# unused for PRIVATE_IDLE seconds, and all of them when it restarts.

TICKETS = {}                    # ticket -> [whose it is, when it was last used]
CHALLENGES = {}                 # Face ID one-time numbers -> when they expire
PRIVATE_LOCK = threading.Lock()


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text):
    try:
        return base64.urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))
    except ValueError:
        raise FilesError("Bad request")


def get_setting(key):
    rows = query("SELECT value FROM settings WHERE key = ?", (key,))
    return rows[0]["value"] if rows else None


def private_key():
    """Where this person's Private password is kept in the settings table."""
    return f"private_password:{my_id()}"


def check_password(password):
    guarded(f"private:{my_id()}", lambda: password_is(get_setting(private_key()), password))


def private_wait():
    return wait_seconds(f"private:{my_id()}")


def new_ticket():
    ticket = secrets.token_urlsafe(32)
    with PRIVATE_LOCK:
        TICKETS[ticket] = [my_id(), clock.time()]
    return ticket


def ticket_ok(ticket):
    """Is this ticket still good? Using it keeps it alive a while longer."""
    now = clock.time()
    with PRIVATE_LOCK:
        for old in [t for t, (_, used) in TICKETS.items() if now - used > PRIVATE_IDLE]:
            del TICKETS[old]
        if ticket in TICKETS and me() and TICKETS[ticket][0] == my_id():
            TICKETS[ticket][1] = now
            return True
    return False


def drop_tickets(ticket=None):
    """Lock Private: one device's ticket, or (no ticket given) all of mine."""
    with PRIVATE_LOCK:
        if ticket is None:
            for mine in [t for t, (owner, _) in TICKETS.items() if owner == my_id()]:
                del TICKETS[mine]
        else:
            TICKETS.pop(ticket, None)


def need_unlocked():
    if not getattr(REQUEST, "unlocked", False):
        raise FilesError("Private is locked.", 401)


def private_status():
    return {"setup": get_setting(private_key()) is not None,
            "unlocked": getattr(REQUEST, "unlocked", False),
            "face_id": ec is not None, "wait": private_wait(),
            "passkeys": query("SELECT id, rp_id, device, created_at FROM passkeys "
                              "WHERE user_id = ? ORDER BY created_at", (my_id(),))}


def setup_private(password):
    """Choose the password for the first time and make the folder."""
    if get_setting(private_key()) is not None:
        raise FilesError("Private already has a password.", 409)
    password = clean_password(password)
    folder = my_folder() / PRIVATE_NAME
    if os.path.lexists(folder) and not folder.is_dir():
        raise FilesError(f"Rename the file called {PRIVATE_NAME} first.", 409)
    folder.mkdir(exist_ok=True)
    query("INSERT INTO settings (key, value) VALUES (?, ?)", (private_key(), hash_password(password)))


def change_password(old, new):
    need_unlocked()
    check_password(old)
    query("UPDATE settings SET value = ? WHERE key = ?",
          (hash_password(clean_password(new)), private_key()))


# ----- Face ID (a "passkey") -----
#
# The phone makes a key pair and keeps the private half locked behind Face
# ID; the Pi keeps only the public half. To unlock, the Pi sends a random
# number, the phone signs it after a Face ID check, and the Pi verifies the
# signature. Nothing secret is ever sent, and it only works on the https
# address the passkey was made on.

def new_challenge():
    now = clock.time()
    challenge = b64url(secrets.token_bytes(32))
    with PRIVATE_LOCK:
        for old in [c for c, until in CHALLENGES.items() if until < now]:
            del CHALLENGES[old]
        CHALLENGES[challenge] = now + 120
    return challenge


def read_client_data(text, kind):
    """Check the browser's note about what was signed: the right kind of
    request, a number this Pi just handed out, from a secure address.
    Returns (the raw note, the site name it was signed for)."""
    raw = unb64url(text)
    try:
        note = json.loads(raw)
        site = urlsplit(note["origin"])
        with PRIVATE_LOCK:
            fresh = CHALLENGES.pop(note["challenge"], 0) > clock.time()
        good = note["type"] == kind and fresh
    except (ValueError, KeyError, TypeError):
        good, site = False, None
    if not good:
        raise FilesError("That Face ID check ran out of time. Try again.")
    if site.scheme != "https" and site.hostname not in ("localhost", "127.0.0.1"):
        raise FilesError("Face ID only works on the https address.")
    return raw, site.hostname


def need_face_id():
    if ec is None:
        raise FilesError("Face ID needs python3-cryptography on the Pi.", 503)


def add_passkey(body):
    """Remember a new device's public key. Only while unlocked, so adding
    Face ID always starts with the password."""
    need_unlocked()
    need_face_id()
    _, site = read_client_data(body.get("client_data"), "webauthn.create")
    key_bytes = unb64url(body.get("public_key"))
    try:
        key = serialization.load_der_public_key(key_bytes)
        usable = isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1"
    except ValueError:
        usable = False
    if not usable or body.get("alg") != -7 or not body.get("id"):
        raise FilesError("This device's Face ID key isn't a kind Pi Calendar can check.")
    query("INSERT OR REPLACE INTO passkeys (id, public_key, rp_id, device, created_at, user_id) "
          "VALUES (?, ?, ?, ?, ?, ?)", (str(body["id"])[:1024], b64url(key_bytes), site,
                                        str(body.get("device", ""))[:100], now_text(), my_id()))


def check_passkey(body):
    """Verify a Face ID unlock. Raises unless everything checks out."""
    need_face_id()
    rows = query("SELECT * FROM passkeys WHERE id = ? AND user_id = ?",
                 (str(body.get("id", "")), my_id()))
    if not rows:
        raise FilesError("This device's Face ID isn't set up for Private.", 403)
    raw, site = read_client_data(body.get("client_data"), "webauthn.get")
    auth = unb64url(body.get("auth_data"))
    # The signed part starts with a hash of the site name and a flags byte:
    # bit 1 = someone was there, bit 4 = they passed Face ID / passcode.
    if site != rows[0]["rp_id"] or len(auth) < 37 or \
            auth[:32] != hashlib.sha256(rows[0]["rp_id"].encode()).digest() or auth[32] & 5 != 5:
        raise FilesError("Face ID check failed.", 403)
    key = serialization.load_der_public_key(unb64url(rows[0]["public_key"]))
    try:
        key.verify(unb64url(body.get("signature")), auth + hashlib.sha256(raw).digest(),
                   ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise FilesError("Face ID check failed.", 403)


def remove_passkey(passkey_id):
    need_unlocked()
    query("DELETE FROM passkeys WHERE id = ? AND user_id = ?", (str(passkey_id), my_id()))


def reset_private():
    """`python3 server.py reset-private`: forget everyone's Private password
    and Face ID devices (the files stay). For when a password is forgotten."""
    query("DELETE FROM settings WHERE key LIKE 'private_password%'")
    query("DELETE FROM passkeys")


# ---------- Files: folders on the Pi you can reach from the phone and laptop ----------


# Held while giving a file its final name, so two uploads arriving at the
# same moment can't both take the same name.
FILES_LOCK = threading.Lock()


FILES_SORTED = False            # has the one-time move into per-person folders been done?
SORT_LOCK = threading.Lock()


def files_root():
    """The folder everything lives in (made on first use). Inside it each
    person has a folder with their name, and there's one called Shared."""
    if FILES_DRIVE and not os.path.ismount(FILES_DRIVE):
        raise FilesError(f"The files drive ({FILES_DRIVE}) is locked or unplugged. "
                         "Unlock it on the Pi, then refresh.", 503)
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    root = FILES_DIR.resolve()
    if not FILES_SORTED:
        sort_out_files(root)
    return root


def sort_out_files(root):
    """Once: files uploaded before accounts existed move into the folder of
    the person who set Pi Calendar up."""
    global FILES_SORTED
    with SORT_LOCK:
        if get_setting("files_sorted") is None:
            owner = query("SELECT name FROM users WHERE admin = 1 ORDER BY created_at LIMIT 1")
            if not owner:
                return
            home = root / owner[0]["name"]
            old = [c for c in root.iterdir()
                   if not c.name.startswith(".") and c.name != SHARED_NAME and c != home]
            home.mkdir(exist_ok=True)
            for child in old:
                child.rename(home / free_name(home, child.name))
            query("INSERT OR REPLACE INTO settings (key, value) VALUES ('files_sorted', '1')")
        FILES_SORTED = True


def others_root():
    """Where everyone else's files (and Shared) live: the second drive if
    one is set up, otherwise the same place as the owner's."""
    if not OTHERS_DIR:
        return files_root()
    if OTHERS_DRIVE and not os.path.ismount(OTHERS_DRIVE):
        raise FilesError(f"The drive for these files ({OTHERS_DRIVE}) is locked or unplugged. "
                         "Unlock it on the Pi, then refresh.", 503)
    Path(OTHERS_DIR).mkdir(parents=True, exist_ok=True)
    return Path(OTHERS_DIR).resolve()


def my_folder():
    folder = (files_root() if me()["admin"] else others_root()) / me()["name"]
    folder.mkdir(exist_ok=True)
    return folder


def shared_folder():
    folder = others_root() / SHARED_NAME
    folder.mkdir(exist_ok=True)
    return folder


def shared_if_there():
    """The Shared folder, or None while its drive is locked (the owner's
    own files, on the other drive, still work then)."""
    try:
        return shared_folder()
    except FilesError:
        return None


def private_folder():
    root = FILES_DIR if me()["admin"] or not OTHERS_DIR else Path(OTHERS_DIR)
    return root.resolve() / me()["name"] / PRIVATE_NAME


def clean_name(name):
    """Check a file or folder name. Names starting with a dot are hidden
    files, which the Files tab leaves alone."""
    name = str(name or "").strip()
    if not name:
        raise FilesError("Give it a name.")
    if name.startswith(".") or "/" in name or "\\" in name or any(ord(c) < 32 for c in name):
        raise FilesError("Names can't start with a dot or contain / or \\.")
    if len(name.encode()) > 200:
        raise FilesError("That name is too long.")
    return name


def find_path(rel):
    """Turn "Photos/2026" from the page into the real path on the Pi: inside
    my own folder, or inside the shared one for "Shared/...". Refuses
    anything that would land outside it (so nobody reaches anyone else's)."""
    parts = [clean_name(part) for part in str(rel or "").split("/") if part]
    if parts and parts[0] == SHARED_NAME:
        base, parts = shared_folder(), parts[1:]
    else:
        base = my_folder()
    path = base.joinpath(*parts)
    # A shortcut (symlink) inside the folder could point anywhere on the Pi.
    real = path.resolve()
    if not real.is_relative_to(base):
        raise FilesError("Not found", 404)
    if is_private(path) or is_private(real):
        need_unlocked()
    return path


def is_private(path):
    """Is this my Private folder or something inside it?"""
    private = private_folder()
    return path == private or private in path.parents


def not_reserved(path):
    """Only the Private and Shared folders themselves may have those names
    at the top of someone's files."""
    if path.parent == my_folder() and path.name in (PRIVATE_NAME, SHARED_NAME):
        raise FilesError(f"The name {path.name} is kept for a special folder.", 409)
    return path


def is_top(path):
    """The top of my files, or of Shared: these can't be moved or deleted."""
    return path in (my_folder(), shared_if_there())


def rel_text(path):
    """The opposite of find_path: the real path back to "Photos/2026"."""
    shared = shared_if_there()
    if shared and (path == shared or shared in path.parents):
        return "/".join((SHARED_NAME,) + path.relative_to(shared).parts)
    return "/".join(path.relative_to(my_folder()).parts)


def find_folder(rel):
    folder = find_path(rel)
    if not folder.is_dir():
        raise FilesError("That folder isn't there any more.", 404)
    return folder


def file_entry(path):
    info = path.stat()
    folder = path.is_dir()
    entry = {"name": path.name, "folder": folder, "size": 0 if folder else info.st_size,
             "modified": datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds")}
    if path == private_folder():
        entry["private"] = True
    elif not folder and thumb_kind(path):
        entry["thumb"] = True
    return entry


def list_folder(rel):
    """What's in one folder (folders first, then A to Z), and how full the drive is."""
    folder = find_folder(rel)
    entries = []
    for child in folder.iterdir():
        try:
            if child.name.startswith("."):
                # Tidy up after uploads that were cut off more than a day ago.
                if child.name.startswith(UPLOAD_PREFIX) and \
                        clock.time() - child.stat().st_mtime > 86400:
                    child.unlink()
            elif not child.is_symlink() and (child.is_dir() or child.is_file()):
                entries.append(file_entry(child))
        except OSError:
            continue                      # vanished or unreadable: leave it out
    entries.sort(key=lambda e: (not e["folder"], e["name"].casefold()))
    if folder == my_folder():
        # The folder everyone can see sits at the top of each person's files.
        shared = shared_if_there()
        entries.insert(0, {**file_entry(shared), "shared": True} if shared else
                       {"name": SHARED_NAME, "folder": True, "size": 0, "modified": "",
                        "shared": True, "offline": True})
    usage = shutil.disk_usage(folder)
    return {"path": rel_text(folder), "entries": entries, "free": usage.free, "total": usage.total,
            "private": {"setup": get_setting(private_key()) is not None,
                        "unlocked": getattr(REQUEST, "unlocked", False)}}


def all_folders():
    """Every folder, as paths like "Photos/2026" (for the Move to list)."""
    shared = shared_if_there()
    found = [SHARED_NAME] if shared else []
    for top in filter(None, (my_folder(), shared)):
        for here, names, _ in os.walk(top):
            names[:] = [n for n in names
                        if not n.startswith(".") and not os.path.islink(os.path.join(here, n))
                        and (getattr(REQUEST, "unlocked", False) or not is_private(Path(here) / n))]
            found += [rel_text(Path(here) / n) for n in names]
            if len(found) > 2000:
                break
    return sorted(found, key=str.casefold)


def free_name(folder, name):
    """"photo.jpg" if nothing there has that name yet, else "photo (2).jpg",
    "photo (3).jpg", ... so an upload never replaces another file."""
    stem, dot, ext = name.rpartition(".")
    if not stem:                          # no extension
        stem, dot, ext = name, "", ""
    candidate, n = name, 2
    while os.path.lexists(folder / candidate):
        candidate = f"{stem} ({n}){dot}{ext}"
        n += 1
    return candidate


def make_folder(rel, name):
    parent = find_folder(rel)
    folder = not_reserved(parent / clean_name(name))
    with FILES_LOCK:
        if os.path.lexists(folder):
            raise FilesError("Something here already has that name.", 409)
        folder.mkdir()
    return file_entry(folder)


def move_entry(rel, to_folder, name):
    """Rename something, move it to another folder, or both."""
    source = find_path(rel)
    if is_top(source) or not os.path.lexists(source):
        raise FilesError("That isn't there any more.", 404)
    folder = find_folder(to_folder)
    target = folder / clean_name(name)
    if target == source:
        return file_entry(source)
    if source == private_folder():
        raise FilesError("The Private folder itself can't be renamed or moved.")
    not_reserved(target)
    if source.is_dir() and (folder == source or source in folder.parents):
        raise FilesError("A folder can't be moved inside itself.")
    with FILES_LOCK:
        if os.path.lexists(target):
            raise FilesError("Something there already has that name.", 409)
        if source.is_file():
            forget_thumbs(source)
        try:
            source.rename(target)
        except OSError as err:
            if err.errno != errno.EXDEV:
                raise
            shutil.move(source, target)     # to another drive: copy across, then remove
    return file_entry(target)


def thumb_kind(path):
    """"picture" or "video" if this server can make a thumbnail of it."""
    suffix = path.suffix.lower()
    if PILImage and suffix in THUMB_PICTURES:
        return "picture"
    if FFMPEG and suffix in THUMB_VIDEOS:
        return "video"
    return None


def thumb_key(path):
    return hashlib.sha1(path.name.encode()).hexdigest()[:16]


def forget_thumbs(path):
    """A file was moved, renamed or deleted: its old thumbnails go too."""
    for old in (path.parent / THUMB_FOLDER).glob(f"{thumb_key(path)}-*"):
        old.unlink(missing_ok=True)


def make_thumb(path, out, kind):
    if kind == "picture":
        with PILImage.open(path) as picture:
            picture.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))   # quick for big JPEGs
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            picture.thumbnail((THUMB_SIZE, THUMB_SIZE))
            picture.save(out, "JPEG", quality=78)
        return
    # A still from one second in (or the very start, for a short clip).
    for at in ("1", "0"):
        subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-ss", at, "-i", str(path),
                        "-frames:v", "1", "-vf",
                        f"scale={THUMB_SIZE}:{THUMB_SIZE}:force_original_aspect_ratio=decrease",
                        "-q:v", "5", "-f", "image2", "-y", str(out)],
                       timeout=60, check=False, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if out.is_file() and out.stat().st_size:
            return
    raise OSError("ffmpeg made no picture")


def thumbnail(rel):
    """The thumbnail file for one picture or video, made the first time it's
    asked for. A file that can't be previewed is remembered, not retried."""
    path = find_path(rel)
    kind = path.is_file() and thumb_kind(path)
    if not kind:
        raise FilesError("No preview", 404)
    info = path.stat()
    stem = f"{thumb_key(path)}-{int(info.st_mtime)}-{info.st_size}"
    cache = path.parent / THUMB_FOLDER
    thumb, failed = cache / f"{stem}.jpg", cache / f"{stem}.none"
    with THUMB_SLOTS:
        if not thumb.is_file() and not failed.exists():
            cache.mkdir(exist_ok=True)
            forget_thumbs(path)                     # older versions of this file
            part = cache / f".part-{new_id()}.jpg"
            try:
                make_thumb(path, part, kind)
                part.rename(thumb)
            except Exception as err:                # a damaged or unusual file
                part.unlink(missing_ok=True)
                failed.touch()
                print(f"No thumbnail for {path.name}: {err}")
    if not thumb.is_file():
        raise FilesError("No preview", 404)
    return path, thumb


def delete_entry(rel):
    """Delete a file, or a folder and everything in it. There is no trash."""
    path = find_path(rel)
    if is_top(path) or not os.path.lexists(path):
        raise FilesError("That isn't there any more.", 404)
    if path == private_folder():
        raise FilesError("The Private folder itself can't be deleted, only what's in it.")
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
        forget_thumbs(path)


def zip_members(folder_rel, names):
    """What goes in a download of several things from one folder: (name in
    the zip, real path) for each file and folder, folders with everything in
    them. Hidden files (thumbnails, cut-off uploads) and shortcuts are left out."""
    if not names:
        raise FilesError("Nothing chosen to download.", 400)
    folder = find_folder(folder_rel)
    members = []
    for name in names:
        path = find_path("/".join(filter(None, (rel_text(folder), name))))
        if path.parent != folder or path == private_folder() or is_top(path) \
                or not os.path.lexists(path) or path.is_symlink():
            raise FilesError(f"“{name}” isn't there any more.", 404)
        if path.is_file():
            members.append((path.name, path))
            continue
        members.append((path.name + "/", path))
        for here, dirs, filenames in os.walk(path):
            here = Path(here)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (here / d).is_symlink())
            inside = here.relative_to(folder).as_posix()
            members += [(f"{inside}/{d}/", here / d) for d in dirs]
            members += [(f"{inside}/{f}", here / f) for f in sorted(filenames)
                        if not f.startswith(".") and (here / f).is_file() and not (here / f).is_symlink()]
    return members


def write_zip(out, members):
    """Write a zip to a stream that can't go backwards (the connection),
    without compressing: pictures and videos don't get smaller, and it
    keeps a Pi from working hard."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as archive:
        for arcname, path in members:
            if arcname.endswith("/"):
                archive.writestr(zipfile.ZipInfo.from_file(path, arcname), b"")
                continue
            info = zipfile.ZipInfo.from_file(path, arcname)
            info.compress_type = zipfile.ZIP_STORED
            with open(path, "rb") as source, archive.open(info, "w") as target:
                shutil.copyfileobj(source, target, CHUNK)


def how_to_send(name):
    """(content type, show in the browser?) for a file. Pictures, video,
    sound, PDFs and plain text open in the browser; everything else downloads.
    Web pages always download: one opened from here could act as the app."""
    kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if kind.startswith(("image/", "video/", "audio/")) or kind == "application/pdf":
        return kind, True
    if (kind.startswith("text/") and kind != "text/html") or kind == "application/json":
        return "text/plain; charset=utf-8", True
    return kind, False


# ---------- Setting up and upgrading the database ----------

def upgrade_database(conn):
    """Add columns that newer versions need to a database made by an older one."""
    for table, columns in ADDED_COLUMNS.items():
        have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column, declaration in columns.items():
            if column not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
                # Older versions had one "alert" (minutes, or empty for none).
                if column == "alerts" and "alert" in have:
                    conn.execute(f"UPDATE {table} SET alerts = CASE WHEN alert IS NULL "
                                 f"THEN '[]' ELSE '[' || alert || ']' END")


def setup_database():
    """Create or upgrade the tables. On the very first start, bring over the
    reminders from the old data.json (which is left in place as a backup)."""
    with closing(sqlite3.connect(DB_FILE)) as conn, conn:
        conn.executescript(SCHEMA)
        upgrade_database(conn)
    if query("SELECT COUNT(*) AS n FROM events")[0]["n"] or not OLD_DATA_FILE.exists():
        return
    try:
        old = json.loads(OLD_DATA_FILE.read_text())["reminders"]
    except (json.JSONDecodeError, KeyError):
        return
    moved = 0
    for r in old:
        alert = r.get("alert", 0)
        try:
            event = clean_event({**r, "alerts": [] if alert is None else [alert]})
        except Invalid:
            continue
        event["id"] = r.get("id") or new_id()
        save_item("events", event, insert=True)
        moved += 1
    print(f"Moved {moved} reminders from {OLD_DATA_FILE.name} into the database.")


# ---------- Daily backups ----------

def backup_now():
    """Copy the database to backups/pi-calendar-YYYY-MM-DD.db (once a day)
    and delete copies older than BACKUP_DAYS."""
    if BACKUP_DRIVE and not os.path.ismount(BACKUP_DRIVE):
        print(f"Backup skipped: {BACKUP_DRIVE} isn't mounted (is the drive plugged in?)")
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / f"pi-calendar-{date.today().isoformat()}.db"
    if not target.exists():
        # SQLite's own backup copies safely even while someone is saving.
        with closing(sqlite3.connect(DB_FILE)) as source, closing(sqlite3.connect(target)) as copy:
            source.backup(copy)
    cutoff = (date.today() - timedelta(days=BACKUP_DAYS)).isoformat()
    for old in BACKUP_DIR.glob("pi-calendar-*.db"):
        if old.stem.removeprefix("pi-calendar-") < cutoff:
            old.unlink()


def backup_forever():
    while True:
        try:
            backup_now()
        except Exception as err:          # never let a failed backup stop the server
            print(f"Backup failed: {err}")
        clock.sleep(3600)                 # check every hour; copies once per day


# ---------- When things happen ----------

def sunday_before(day):
    return day - timedelta(days=(day.weekday() + 1) % 7)   # Python: Monday = 0


def starts_on(event, day):
    """Does a copy of this event start on this day?"""
    first = date.fromisoformat(event["date"])
    if day < first:
        return False
    every, repeat = event["every"], event["repeat"]
    if repeat == "none":
        return day == first
    if repeat == "daily":
        return (day - first).days % every == 0
    if repeat == "weekly":
        weeks = (sunday_before(day) - sunday_before(first)).days // 7
        return weeks % every == 0 and (day.weekday() + 1) % 7 in event["days"]
    if repeat == "monthly":
        months = (day.year - first.year) * 12 + day.month - first.month
        return day.day == first.day and months % every == 0
    return (day.month, day.day) == (first.month, first.day) and (day.year - first.year) % every == 0


def length_in_days(event):
    if not event["end_date"]:
        return 0
    return (date.fromisoformat(event["end_date"]) - date.fromisoformat(event["date"])).days


def first_day(event):
    """The first day the event actually happens (a weekly event set up on a
    Wednesday that only repeats on Fridays first happens that Friday)."""
    day = date.fromisoformat(event["date"])
    for offset in range(7 * 52):
        if starts_on(event, day + timedelta(days=offset)):
            return day + timedelta(days=offset)
    return day


def nice_time(t):
    return t.strftime("%I:%M %p").lstrip("0")


def heads_up(minutes):
    if minutes == 0:
        return "now"
    for size, word in ((10080, "week"), (1440, "day"), (60, "hour")):
        if minutes % size == 0:
            n = minutes // size
            return f"in {n} {word}{'s' if n > 1 else ''}"
    return f"in {minutes} minutes"


def alerts_between(start, end, events, tasks):
    """Every alert that should go off from `start` up to (not including) `end`,
    as dicts the laptop pop-ups and phone notifications can show."""
    found = []
    longest = timedelta(minutes=max(ALERTS))

    for e in events:
        if not e["alerts"]:
            continue
        at = ALL_DAY_TIME if e["all_day"] else time.fromisoformat(e["time"])
        day = (start - timedelta(days=1)).date()
        while day <= (end + longest).date():
            if starts_on(e, day):
                begins = datetime.combine(day, at)
                for minutes in e["alerts"]:
                    fire = begins - timedelta(minutes=minutes)
                    if start <= fire < end:
                        when = "Today" if e["all_day"] and minutes < 1440 else \
                            ("All day" if e["all_day"] else f"{nice_time(begins)}")
                        bits = [f"Starts {heads_up(minutes)}" if not e["all_day"] else when,
                                f"at {e['location']}" if e["location"] else ""]
                        if e["all_day"] and minutes >= 1440:
                            bits[0] = f"{begins.strftime('%A')} (all day)"
                        found.append({"key": f"event:{e['id']}:{begins.isoformat()}:{minutes}",
                                      "kind": "event", "id": e["id"], "title": e["title"],
                                      "message": " · ".join(b for b in bits if b),
                                      "fire_at": fire.isoformat(timespec="minutes"),
                                      "important": False})
            day += timedelta(days=1)

    for t in tasks:
        if t["done"] or not t["due_date"]:
            continue
        due = datetime.combine(date.fromisoformat(t["due_date"]),
                               time.fromisoformat(t["due_time"]) if t["due_time"] else ALL_DAY_TIME)
        for minutes in t["alerts"]:
            fire = due - timedelta(minutes=minutes)
            if start <= fire < end:
                message = "Due now" if minutes == 0 else f"Due {heads_up(minutes)}"
                if not t["due_time"]:
                    message = "Due today" if minutes < 1440 else f"Due {due.strftime('%A')}"
                found.append({"key": f"task:{t['id']}:{minutes}", "kind": "task", "id": t["id"],
                              "title": t["title"], "message": message,
                              "fire_at": fire.isoformat(timespec="minutes"),
                              "important": t["important"]})
        # Important and overdue: keep nagging every NAG_MINUTES while awake.
        if t["important"]:
            # Nags land on the quarter hours (:00, :15, ...) after the due time.
            nag = max(due, start).replace(second=0, microsecond=0)
            nag += timedelta(minutes=-nag.minute % NAG_MINUTES)
            if nag <= due:
                nag += timedelta(minutes=NAG_MINUTES)
            while nag < end:
                if NAG_HOURS[0] <= nag.hour < NAG_HOURS[1]:
                    found.append({"key": f"nag:{t['id']}:{nag.isoformat(timespec='minutes')}",
                                  "kind": "task", "id": t["id"], "title": t["title"],
                                  "message": f"★ Overdue since {due.strftime('%a')} {nice_time(due)}",
                                  "fire_at": nag.isoformat(timespec="minutes"),
                                  "important": True, "nag": True})
                nag += timedelta(minutes=NAG_MINUTES)

    return sorted(found, key=lambda a: a["fire_at"])


# ---------- Calendar feed for the phone ----------

ICAL_DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"]
# Calendar files name colors with standard web color names.
ICAL_COLORS = {"green": "seagreen", "blue": "royalblue", "purple": "mediumpurple",
               "pink": "hotpink", "orange": "darkorange", "gray": "gray"}


def ical_text(text):
    """Escape text for a calendar file: \\ ; , and newlines are special."""
    return (text.replace("\\", "\\\\").replace(";", "\\;")
                .replace(",", "\\,").replace("\n", "\\n"))


def ical_fold(line):
    """Calendar files want lines of at most 75 bytes; longer ones continue
    on the next line, which starts with a space."""
    out, current = [], b""
    for char in line:
        encoded = char.encode()
        if len(current) + len(encoded) > 75:
            out.append(current.decode())
            current = b" "
        current += encoded
    out.append(current.decode())
    return "\r\n".join(out)


def ical_alarms(title, minutes_after_start_list):
    """The alarms are what make the phone pop up notifications.
    TRIGGER:-PT10M is 10 minutes before the start; PT540M is 9 hours after."""
    lines = []
    if not FEED_ALARMS:
        return lines
    for minutes in minutes_after_start_list:
        sign = "-" if minutes < 0 else ""
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{ical_text(title)}",
                  f"TRIGGER:{sign}PT{abs(minutes)}M", "END:VALARM"]
    return lines


def ical_date(day):
    return day.strftime("%Y%m%d")


def build_calendar(events, tasks):
    """Turn events and unfinished tasks with due dates into an iCalendar
    (.ics) feed that phones can subscribe to."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    all_day_offset = ALL_DAY_TIME.hour * 60 + ALL_DAY_TIME.minute
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Pi Calendar//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Pi Calendar",
        "REFRESH-INTERVAL;VALUE=DURATION:PT15M",
        "X-PUBLISHED-TTL:PT15M",
    ]
    for e in events:
        # No time zone on purpose ("floating" time): 17:00 means 5pm
        # wherever the phone is, which is what a personal reminder wants.
        first = first_day(e)
        last = first + timedelta(days=length_in_days(e))
        lines += ["BEGIN:VEVENT", f"UID:{e['id']}@pi-calendar", f"DTSTAMP:{stamp}"]
        if e["all_day"]:
            lines += [f"DTSTART;VALUE=DATE:{ical_date(first)}",
                      f"DTEND;VALUE=DATE:{ical_date(last + timedelta(days=1))}"]
        else:
            lines.append(f"DTSTART:{ical_date(first)}T{e['time'].replace(':', '')}00")
            lines.append(f"DTEND:{ical_date(last)}T{e['end'].replace(':', '')}00"
                         if e["end"] else "DURATION:PT15M")
        lines += [f"SUMMARY:{ical_text(e['title'])}", f"COLOR:{ICAL_COLORS[e['color']]}"]
        if e["location"]:
            lines.append(f"LOCATION:{ical_text(e['location'])}")
        if e["note"]:
            lines.append(f"DESCRIPTION:{ical_text(e['note'])}")
        if e["tags"]:
            lines.append("CATEGORIES:" + ",".join(ical_text(t) for t in e["tags"]))
        if e["repeat"] != "none":
            rule = f"RRULE:FREQ={e['repeat'].upper()};INTERVAL={e['every']}"
            if e["repeat"] == "weekly":
                rule += ";BYDAY=" + ",".join(ICAL_DAYS[d] for d in e["days"])
            lines.append(rule)
        offset = all_day_offset if e["all_day"] else 0
        lines += ical_alarms(e["title"], [offset - a for a in e["alerts"]])
        lines.append("END:VEVENT")

    for t in tasks:
        if t["done"] or not t["due_date"]:
            continue
        day = date.fromisoformat(t["due_date"])
        title = f"☐ {t['title']}"
        lines += ["BEGIN:VEVENT", f"UID:task-{t['id']}@pi-calendar", f"DTSTAMP:{stamp}"]
        if t["due_time"]:
            lines += [f"DTSTART:{ical_date(day)}T{t['due_time'].replace(':', '')}00", "DURATION:PT15M"]
            offset = 0
        else:
            lines += [f"DTSTART;VALUE=DATE:{ical_date(day)}",
                      f"DTEND;VALUE=DATE:{ical_date(day + timedelta(days=1))}"]
            offset = all_day_offset
        details = f"List: {t['list']}" + (f"\n{t['note']}" if t["note"] else "")
        lines += [f"SUMMARY:{ical_text(title)}", f"DESCRIPTION:{ical_text(details)}"]
        lines += ical_alarms(title, [offset - a for a in t["alerts"]])
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(ical_fold(line) for line in lines) + "\r\n"


# ---------- Lock screen widget ----------

def widget_data(days=7):
    """A short summary for the phone's widget: the next week's events and
    the tasks still to do, most pressing first."""
    now = datetime.now()
    today = now.date()
    events, tasks = list_items("events"), list_items("tasks")
    coming = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        for e in events:
            if not starts_on(e, day):
                continue
            # Skip what's already over today.
            if offset == 0 and not e["all_day"] and (e["end"] or e["time"]) < now.strftime("%H:%M"):
                continue
            label = "Today" if offset == 0 else "Tomorrow" if offset == 1 else day.strftime("%a")
            coming.append({"title": e["title"], "date": day.isoformat(), "day": label,
                           "time": "" if e["all_day"] else nice_time(time.fromisoformat(e["time"])),
                           "sort": day.isoformat() + ("" if e["all_day"] else e["time"])})
    coming.sort(key=lambda c: c["sort"])

    todo = []
    for t in tasks:
        if t["done"]:
            continue
        due = t["due_date"] and datetime.combine(
            date.fromisoformat(t["due_date"]),
            time.fromisoformat(t["due_time"]) if t["due_time"] else time(23, 59))
        todo.append({"title": t["title"], "important": t["important"],
                     "overdue": bool(due and due < now),
                     "due": "" if not due else "Today" if due.date() == today
                     else due.strftime("%a") if 0 < (due.date() - today).days < 7
                     else due.strftime("%b %-d"),
                     "sort": (t["due_date"] or "9999") + (t["due_time"] or "99")})
    todo.sort(key=lambda t: (not t["overdue"], not t["important"], t["sort"]))
    return {"name": me()["name"], "updated": now.isoformat(timespec="minutes"),
            "events": [{k: c[k] for k in ("title", "day", "time", "date")} for c in coming[:12]],
            "tasks": [{k: t[k] for k in ("title", "important", "overdue", "due")} for t in todo[:12]],
            "open_tasks": len(todo)}


# ---------- Phone notifications ----------

PUSH_KEYS = None          # set at start-up if webpush is available


def push_to(user_id, payload):
    """Send one notification to each of one person's phones; forget phones
    that have unsubscribed. Returns how many it reached."""
    reached = 0
    for sub in query("SELECT * FROM push_subscriptions WHERE user_id = ?", (user_id,)):
        try:
            status = webpush.send(PUSH_KEYS, sub, payload)
        except OSError as err:
            print(f"Push failed ({sub['device'] or 'a device'}): {err}")
            continue
        if status in (404, 410):
            query("DELETE FROM push_subscriptions WHERE endpoint = ?", (sub["endpoint"],))
        elif status < 300:
            reached += 1
        else:
            print(f"Push service said {status} for {sub['device'] or 'a device'}")
    return reached


def push_forever():
    """Once a minute, send that minute's alerts to the phones."""
    while True:
        now = datetime.now()
        clock.sleep(60 - now.second - now.microsecond / 1e6 + 1)    # just after the minute
        minute = datetime.now().replace(second=0, microsecond=0)
        try:
            for person in people():
                due = alerts_between(minute, minute + timedelta(minutes=1),
                                     list_items("events", person["id"]), list_items("tasks", person["id"]))
                for alert in due:
                    push_to(person["id"], {"title": ("★ " if alert["important"] else "") + alert["title"],
                                           "message": alert["message"], "key": alert["key"],
                                           "important": alert["important"]})
        except Exception as err:            # never let one bad minute stop the loop
            print(f"Push loop error: {err}")


MANIFEST = {
    "name": "Pi Calendar", "short_name": "Pi Calendar", "start_url": "/#today",
    "display": "standalone", "background_color": "#1b1b1b", "theme_color": "#1b1b1b",
    "icons": [{"src": "/icon.png", "sizes": "256x256", "type": "image/png"}],
}


# ---------- Web server ----------

# What can be fetched without signing in: the page itself and its icons.
PUBLIC = {"/", "/index.html", "/icon.png", "/favicon.ico", "/apple-touch-icon.png",
          "/manifest.json", "/sw.js", "/widget.js", "/api/me",
          "/api/account/first", "/api/account/login"}
# What also accepts a person's key in the address (?key=...) instead.
KEY_ROUTES = {"/calendar.ics", "/api/alerts", "/api/widget"}
# The phone's calendar subscription carries the key inside the address
# (/feed/<key>/calendar.ics): some phones refuse a subscription address
# with a ?question on the end.
FEED_PATH = re.compile(r"/feed/([A-Za-z0-9_-]+)/calendar\.ics")

# /photos/fox-kit.jpg, /photos/index.json, /vendor/pdf.min.js: plain names only.
STATIC_PATH = re.compile(r"/(photos|vendor)/([a-z0-9][a-z0-9.-]*)\.(jpg|json|js)")

# /api/events, /api/tasks, ... or one item like /api/tasks/abc123.
# /api/reminders is the old name for events.
API_PATH = re.compile(r"/api/(events|tasks|notes|checklists|reminders)(?:/([0-9a-f]+))?")
DONE_PATH = re.compile(r"/api/tasks/([0-9a-f]+)/done")


class Handler(BaseHTTPRequestHandler):
    def send_body(self, body, content_type, status=200, cache=None, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if cache:
            self.send_header("Cache-Control", cache)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200, cookie=None):
        self.send_body(json.dumps(data).encode(), "application/json", status, cookie=cookie)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return None

    @property
    def route(self):
        return urlsplit(self.path).path

    def asked(self, name):
        """One value from the address, e.g. the Photos in ?path=Photos."""
        return parse_qs(urlsplit(self.path).query).get(name, [""])[0]

    # ----- Who is asking -----

    def cookie(self, name):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except Exception:               # a garbled cookie is just no cookie
            return ""
        return cookies[name].value if name in cookies else ""

    def ticket(self):
        return self.cookie(PRIVATE_COOKIE)

    def make_cookie(self, name, value, days=None, same_site="Strict"):
        """A cookie scripts on the page can't read and other sites can't send."""
        text = f"{name}={value}; Path=/; HttpOnly; SameSite={same_site}"
        if not value:
            text += "; Max-Age=0"
        elif days:
            text += f"; Max-Age={days * 86400}"
        if self.headers.get("X-Forwarded-Proto") == "https":
            text += "; Secure"
        return text

    def ticket_cookie(self, ticket):
        """Private's ticket is dropped when the browser closes."""
        return self.make_cookie(PRIVATE_COOKIE, ticket)

    def check_ticket(self):
        """Work out who this request is from and whether their Private is
        unlocked. Returns False (after answering "sign in") if they must
        sign in first."""
        route = self.route
        user = user_for_login(self.cookie(LOGIN_COOKIE))
        if not user and (route in KEY_ROUTES or DONE_PATH.fullmatch(route)):
            user = user_for_key(self.asked("key"))
        if (feed := FEED_PATH.fullmatch(route)):
            user = user_for_key(feed[1])    # whose feed it is, whoever is asking
        REQUEST.user = user
        # Only file requests count as "using" the ticket and keep it alive.
        REQUEST.unlocked = bool(user) and ticket_ok(self.ticket()) \
            if route.startswith(("/api/files", "/files/", "/thumbs/", "/api/private")) else False
        if user or route in PUBLIC:
            return True
        self.send_json({"error": "Sign in first.", "signin": True}, 401)
        return False

    def me_reply(self, cookie=None, status=200):
        user = me()
        self.send_json({"user": user and {"id": user["id"], "name": user["name"],
                                          "admin": bool(user["admin"]), "key": user["key"]},
                        "prefs": get_prefs() if user else None,
                        "people": people() if user else [],
                        "first": not user and not people()}, status, cookie=cookie)

    def account_action(self, action):
        body = self.read_json()
        if not isinstance(body, dict):
            return self.send_json({"error": "Bad request"}, 400)
        cookie = None
        try:
            if action in ("first", "login"):
                REQUEST.user = first_account(body.get("name"), body.get("password")) \
                    if action == "first" else sign_in(body.get("name"), body.get("password"))
            elif action == "logout":
                query("DELETE FROM logins WHERE token = ?", (self.cookie(LOGIN_COOKIE),))
                drop_tickets(self.ticket())
                REQUEST.user = None
                cookie = self.make_cookie(LOGIN_COOKIE, "", same_site="Lax")
            elif action == "password":
                guarded(f"login:{me()['name'].lower()}",
                        lambda: password_is(me()["password"], body.get("old")))
                set_account_password(my_id(), body.get("new"))
            elif action == "add":
                need_admin()
                add_user(body.get("name"), body.get("password"))
            elif action == "reset":
                need_admin()
                if not query("SELECT 1 FROM users WHERE id = ?", (str(body.get("id")),)):
                    raise FilesError("Not found", 404)
                set_account_password(str(body.get("id")), body.get("password"))
            else:
                return self.send_json({"error": "Not found"}, 404)
        except FilesError as err:
            return self.send_json({"error": str(err)}, err.status)
        if action in ("first", "login", "password"):
            # Lax (not Strict) so tapping a notification still finds you signed in.
            cookie = self.make_cookie(LOGIN_COOKIE, new_login(me()), LOGIN_DAYS, "Lax")
        self.me_reply(cookie)

    # ----- Private -----

    def private_action(self, action):
        body = self.read_json()
        if not isinstance(body, dict):
            return self.send_json({"error": "Bad request"}, 400)
        cookie = None
        try:
            if action == "setup":
                setup_private(body.get("password"))
            elif action == "unlock":
                check_password(body.get("password"))
            elif action == "lock":
                drop_tickets(self.ticket())
                REQUEST.unlocked = False
                cookie = self.ticket_cookie("")
            elif action == "password":
                change_password(body.get("old"), body.get("new"))
                drop_tickets()                      # every device unlocks again
            elif action == "passkey/challenge":
                return self.send_json({"challenge": new_challenge()})
            elif action == "passkey/add":
                add_passkey(body)
            elif action == "passkey/unlock":
                check_passkey(body)
            elif action == "passkey/remove":
                remove_passkey(body.get("id"))
            else:
                return self.send_json({"error": "Not found"}, 404)
        except FilesError as err:
            return self.send_json({"error": str(err), "wait": private_wait()}, err.status)
        if action in ("setup", "unlock", "passkey/unlock", "password"):
            cookie = self.ticket_cookie(new_ticket())
            REQUEST.unlocked = True
        self.send_json(private_status(), cookie=cookie)

    # ----- Files -----

    def files_reply(self, action, status=200):
        """Run one files action and send what it returns, or a friendly error."""
        try:
            result = action()
        except FilesError as err:
            return self.send_json({"error": str(err), "locked": err.status == 401}, err.status)
        except OSError as err:
            return self.send_json({"error": f"The Pi couldn't do that: {err.strerror or err}"}, 500)
        self.send_json(result if result is not None else {"ok": True}, status)

    def receive_upload(self):
        """Save the file being sent into ?path= as ?name=. It arrives under a
        hidden name and only gets its real one once every byte is in."""
        try:
            length = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        try:
            if length < 0:
                raise FilesError("Bad request", 411)
            folder = find_folder(self.asked("path"))
            name = clean_name(self.asked("name"))
            if length > shutil.disk_usage(folder).free - KEEP_FREE:
                raise FilesError("There isn't enough room left on the drive for that.", 507)
            not_reserved(folder / name)
        except FilesError as err:
            # Take in a small file anyway so the page gets the message
            # instead of a dropped connection.
            if 0 < length <= 8 * CHUNK:
                self.rfile.read(length)
            return self.send_json({"error": str(err), "locked": err.status == 401}, err.status)

        part = folder / f"{UPLOAD_PREFIX}{new_id()}"
        try:
            with open(part, "wb") as out:
                left = length
                while left:
                    chunk = self.rfile.read(min(CHUNK, left))
                    if not chunk:
                        raise ConnectionError("upload cut off")
                    out.write(chunk)
                    left -= len(chunk)
            with FILES_LOCK:
                target = folder / free_name(folder, name)
                part.rename(target)
        except ConnectionError:
            # The phone or laptop went away mid-upload: nobody to answer.
            part.unlink(missing_ok=True)
            self.close_connection = True
            return
        except OSError as err:
            part.unlink(missing_ok=True)
            return self.send_json({"error": f"The Pi couldn't save that: {err.strerror or err}"}, 500)
        ticket_ok(self.ticket())        # a long upload shouldn't end with Private locked
        self.send_json(file_entry(target), 201)

    def send_zip(self):
        """Several files or folders from one folder, as one .zip download."""
        names = parse_qs(urlsplit(self.path).query).get("name", [])
        try:
            members = zip_members(self.asked("path"), names)
        except FilesError as err:
            return self.send_json({"error": str(err)}, err.status)
        folder = self.asked("path").rstrip("/").split("/")[-1] or "Files"
        name = (names[0] if len(names) == 1 else folder) + ".zip"
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        # Its size isn't known until it's written, so the end of the
        # connection marks the end of the file.
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            write_zip(self.wfile, members)
        except (BrokenPipeError, ConnectionResetError):
            pass                                    # they cancelled the download
        except OSError as err:
            print(f"Zip download stopped: {err}")

    def send_file(self, rel):
        """Send one file. Handles "just bytes 1000 to 1999" requests (Range),
        which phones need to play video and to resume downloads."""
        try:
            path = find_path(rel)
            if not path.is_file():
                raise FilesError("Not found", 404)
            size = path.stat().st_size
        except FilesError as err:
            return self.send_json({"error": str(err)}, err.status)
        except OSError:
            return self.send_json({"error": "Not found"}, 404)

        start, end, status = 0, size - 1, 200
        wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        if wanted and (wanted[1] or wanted[2]):
            if wanted[1]:
                start = int(wanted[1])
                end = min(int(wanted[2]), size - 1) if wanted[2] else size - 1
            else:                                   # "bytes=-500": the last 500
                start = max(size - int(wanted[2]), 0)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            status = 206

        kind, show = how_to_send(path.name)
        if self.asked("download"):
            show = False
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Disposition", ("inline" if show else "attachment") +
                         f"; filename*=UTF-8''{quote(path.name)}")
        # Believe the type above rather than guessing, and never let a file
        # (an SVG picture can hold a script) act as part of the app.
        self.send_header("X-Content-Type-Options", "nosniff")
        if kind != "application/pdf":               # browsers' PDF viewers refuse to run sandboxed
            self.send_header("Content-Security-Policy", "sandbox")
        # Browsers must not keep their own copy of anything from Private.
        self.send_header("Cache-Control", "no-store" if is_private(path) else "private, no-cache")
        self.end_headers()
        try:
            with open(path, "rb") as source:
                source.seek(start)
                left = end - start + 1
                while left:
                    chunk = source.read(min(CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            self.close_connection = True            # they stopped watching or downloading

    def api_target(self):
        """Return (kind, id) for an API path, e.g. ("tasks", "abc123"), or None."""
        match = API_PATH.fullmatch(self.route)
        if not match:
            return None
        kind = "events" if match.group(1) == "reminders" else match.group(1)
        return kind, match.group(2)

    def do_GET(self):
        route = self.route
        if not self.check_ticket():
            return
        if route in ("/", "/index.html"):
            # Always check for a newer copy, so an update shows up straight away.
            self.send_body((BASE / "index.html").read_bytes(), "text/html; charset=utf-8",
                           cache="no-cache")
        elif route in ("/icon.png", "/favicon.ico", "/apple-touch-icon.png"):
            # Your own icon, if you've put one next to server.py as icon.local.png
            icon = BASE / "icon.local.png"
            self.send_body((icon if icon.is_file() else BASE / "icon.png").read_bytes(),
                           "image/png", cache="max-age=86400")
        elif route == "/manifest.json":
            self.send_body(json.dumps(MANIFEST).encode(), "application/manifest+json")
        elif route == "/sw.js":
            self.send_body((BASE / "sw.js").read_bytes(), "text/javascript", cache="no-cache")
        elif route == "/api/push":
            self.send_json({"available": PUSH_KEYS is not None,
                            "key": PUSH_KEYS.public if PUSH_KEYS else None,
                            "devices": query("SELECT COUNT(*) AS n FROM push_subscriptions "
                                             "WHERE user_id = ?", (my_id(),))[0]["n"]})
        elif route == "/calendar.ics" or FEED_PATH.fullmatch(route):
            body = build_calendar(list_items("events"), list_items("tasks"))
            self.send_body(body.encode(), "text/calendar; charset=utf-8")
        elif route == "/api/alerts":
            # Alerts from now for the next ?hours= (default 48, at most a week),
            # for the laptop pop-ups to work from, even offline for a while.
            try:
                hours = min(int(parse_qs(urlsplit(self.path).query).get("hours", ["48"])[0]), 168)
            except ValueError:
                hours = 48
            start = datetime.now().replace(second=0, microsecond=0)
            self.send_json(alerts_between(start, start + timedelta(hours=hours),
                                          list_items("events"), list_items("tasks")))
        elif route == "/api/me":
            self.me_reply()
        elif (match := STATIC_PATH.fullmatch(route)):
            # The built-in wallpaper photos and the PDF viewer: fixed files
            # that never change, so browsers may keep them.
            kind = {"jpg": "image/jpeg", "json": "application/json", "js": "text/javascript"}[match[3]]
            wanted = BASE / match[1] / f"{match[2]}.{match[3]}"
            if not wanted.is_file():
                return self.send_json({"error": "Not found"}, 404)
            self.send_body(wanted.read_bytes(), kind,
                           cache="no-cache" if match[3] == "json" else "private, max-age=2592000")
        elif route == "/wallpaper":
            prefs, photo = get_prefs(), WALLPAPER_DIR / my_id()
            if not prefs["photo"] or not photo.is_file():
                return self.send_json({"error": "Not found"}, 404)
            # Its address changes whenever the photo does, so it can be kept a long time.
            self.send_body(photo.read_bytes(), prefs["photo_type"], cache="private, max-age=31536000")
        elif route == "/widget.js":
            self.send_body((BASE / "phone" / "pi-calendar-widget.js").read_bytes(),
                           "text/javascript; charset=utf-8", cache="no-cache")
        elif route == "/api/widget":
            self.send_json(widget_data())
        elif route == "/api/private":
            self.send_json(private_status())
        elif route == "/api/files":
            self.files_reply(lambda: list_folder(self.asked("path")))
        elif route == "/api/files/folders":
            self.files_reply(all_folders)
        elif route == "/api/files/zip":
            self.send_zip()
        elif route.startswith("/files/"):
            self.send_file(unquote(route.removeprefix("/files/")))
        elif route.startswith("/thumbs/"):
            try:
                path, thumb = thumbnail(unquote(route.removeprefix("/thumbs/")))
                body = thumb.read_bytes()
            except FilesError as err:
                return self.send_json({"error": str(err)}, err.status)
            except OSError:
                return self.send_json({"error": "No preview"}, 404)
            # The address carries the file's date, so a changed file gets a new
            # one; Private previews are never kept by the browser.
            self.send_body(body, "image/jpeg",
                           cache="no-store" if is_private(path) else "private, max-age=31536000")
        elif (target := self.api_target()) and not target[1]:
            self.send_json(list_items(target[0]))
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        if not self.check_ticket():
            return
        if self.route.startswith("/api/account/"):
            return self.account_action(self.route.removeprefix("/api/account/"))
        if self.route == "/api/prefs":
            body = self.read_json()
            if not isinstance(body, dict):
                return self.send_json({"error": "Bad request"}, 400)
            body.pop("_photo", None)
            return self.send_json(save_prefs(body))
        if self.route == "/api/wallpaper":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if not 0 < length <= WALLPAPER_LIMIT:
                return self.send_json({"error": "That photo is too big."}, 413)
            return self.files_reply(lambda: save_wallpaper(self.rfile.read(length)))
        if self.route.startswith("/api/push/"):
            return self.push_action(self.route.removeprefix("/api/push/"))
        if self.route.startswith("/api/private/"):
            return self.private_action(self.route.removeprefix("/api/private/"))

        if self.route == "/api/files/upload":
            return self.receive_upload()
        if self.route in ("/api/files/folder", "/api/files/move"):
            body = self.read_json()
            if not isinstance(body, dict):
                return self.send_json({"error": "Bad request"}, 400)
            if self.route == "/api/files/folder":
                return self.files_reply(lambda: make_folder(body.get("path"), body.get("name")), 201)
            return self.files_reply(lambda: move_entry(body.get("path"), body.get("to"), body.get("name")))

        # Shortcut used by the laptop pop-up's Done button
        if match := DONE_PATH.fullmatch(self.route):
            task = get_item("tasks", match.group(1))
            if not task:
                return self.send_json({"error": "Not found"}, 404)
            old = dict(task)
            task["done"] = True
            stamp_task(task, old)
            save_item("tasks", task, insert=False)
            return self.send_json(task)

        target = self.api_target()
        if not target or target[1]:
            return self.send_json({"error": "Not found"}, 404)
        kind = target[0]
        body = self.read_json()
        if not isinstance(body, dict):
            return self.send_json({"error": "Bad request"}, 400)
        try:
            item = KINDS[kind][1](body)
        except Invalid as err:
            return self.send_json({"error": str(err)}, 400)
        item["id"] = new_id()
        item["owner"] = my_id()
        item["shared"] = body.get("shared") is True
        KINDS[kind][4](item, None)
        save_item(kind, item, insert=True)
        self.send_json(item, 201)

    def push_action(self, action):
        """subscribe / unsubscribe this phone, or send a test notification."""
        if PUSH_KEYS is None:
            return self.send_json({"error": "Phone notifications aren't set up on the Pi yet."}, 503)
        body = self.read_json() or {}
        if action == "test":
            reached = push_to(my_id(), {"title": "Pi Calendar", "message": "Notifications are working. 🎉",
                                        "key": f"test-{new_id()}"})
            return self.send_json({"reached": reached})
        endpoint = str(body.get("endpoint", ""))
        if not endpoint.startswith("https://"):
            return self.send_json({"error": "Bad request"}, 400)
        if action == "unsubscribe":
            query("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
            return self.send_json({"ok": True})
        keys = body.get("keys") or {}
        if action != "subscribe" or not keys.get("p256dh") or not keys.get("auth"):
            return self.send_json({"error": "Bad request"}, 400)
        query("INSERT OR REPLACE INTO push_subscriptions (endpoint, p256dh, auth, device, created_at, user_id) "
              "VALUES (?, ?, ?, ?, ?, ?)", (endpoint, str(keys["p256dh"]), str(keys["auth"]),
                                            str(body.get("device", ""))[:100], now_text(), my_id()))
        self.send_json({"ok": True}, 201)

    def do_PUT(self):
        if not self.check_ticket():
            return
        target = self.api_target()
        body = self.read_json()
        if not target or not target[1] or not isinstance(body, dict):
            return self.send_json({"error": "Bad request"}, 400)
        kind, item_id = target
        old = get_item(kind, item_id)
        if not old:
            return self.send_json({"error": "Not found"}, 404)
        try:
            item = KINDS[kind][1](body)
        except Invalid as err:
            return self.send_json({"error": str(err)}, 400)
        item["id"] = item_id
        item["owner"] = old["owner"]
        # Only whoever made it decides whether it's shared.
        item["shared"] = body.get("shared") is True if old["owner"] == my_id() else old["shared"]
        KINDS[kind][4](item, old)
        save_item(kind, item, insert=False)
        self.send_json(item)

    def do_DELETE(self):
        if not self.check_ticket():
            return
        if self.route == "/api/files":
            return self.files_reply(lambda: delete_entry(self.asked("path")))
        target = self.api_target()
        if not target or not target[1]:
            return self.send_json({"error": "Bad request"}, 400)
        kind, item_id = target
        if not get_item(kind, item_id):
            return self.send_json({"error": "Not found"}, 404)
        query(f"DELETE FROM {KINDS[kind][0]} WHERE id = ?", (item_id,))
        self.send_json({"deleted": item_id})


if __name__ == "__main__":
    setup_database()
    if sys.argv[1:2] == ["set-password"] and len(sys.argv) == 3:
        import getpass
        found = query("SELECT * FROM users WHERE lower(name) = lower(?)", (sys.argv[2],))
        if not found:
            sys.exit(f"Nobody is called {sys.argv[2]}. People: " + ", ".join(u["name"] for u in people()))
        try:
            set_account_password(found[0]["id"], getpass.getpass(f"New password for {found[0]['name']}: "))
        except FilesError as err:
            sys.exit(str(err))
        print("Password changed. Their devices need to sign in again.")
        sys.exit()
    if sys.argv[1:] == ["reset-private"]:
        reset_private()
        print("Private's password and Face ID devices are forgotten; the files are untouched.\n"
              "Restart Pi Calendar, then set a new password in the Files tab straight away.")
        sys.exit()
    threading.Thread(target=backup_forever, daemon=True).start()
    if webpush:
        PUSH_KEYS = webpush.Keys(PUSH_KEY_FILE)
        threading.Thread(target=push_forever, daemon=True).start()
    else:
        print("Phone notifications off: install python3-cryptography to turn them on.")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Pi Calendar running on http://{HOST}:{PORT}  (Ctrl+C to stop)")
    if not PILImage:
        print("No picture thumbnails in Files: install python3-pil to turn them on.")
    if not FFMPEG:
        print("No video thumbnails in Files: install ffmpeg to turn them on.")
    print(f"Files are kept in {FILES_DIR}" +
          (f"; other people's and Shared in {OTHERS_DIR}" if OTHERS_DIR else ""))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
