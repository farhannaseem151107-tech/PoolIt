"""SQLite storage and a small, clearly synthetic demo dataset."""
from __future__ import annotations

import sqlite3
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "poolit.db"


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _require_member(db, pool_id: int, member_id: int, access_key: str):
    if not isinstance(access_key, str) or not access_key or len(access_key) > 200:
        raise PermissionError("A valid pool member access key is required.")
    row = db.execute("SELECT access_key_hash FROM members WHERE id=? AND pool_id=?", (member_id, pool_id)).fetchone()
    if not row or not row["access_key_hash"] or not hmac.compare_digest(row["access_key_hash"], _hash_key(access_key)):
        raise PermissionError("This chat is available only to the matching pool member with their access key.")
    return db.execute("SELECT * FROM members WHERE id=? AND pool_id=?", (member_id, pool_id)).fetchone()


def _system_message(db, pool_id: int, content: str, event_key: str | None = None):
    db.execute("""INSERT OR IGNORE INTO chat_messages(pool_id, member_id, sender_name, kind, content, created_at, event_key)
                  VALUES(?, NULL, 'PoolIt', 'system', ?, ?, ?)""",
               (pool_id, content[:1200], datetime.now().isoformat(timespec="seconds"), event_key))


def _migrate_columns(db, table: str, columns: dict[str, str]):
    existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS pools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            creator TEXT NOT NULL,
            restaurant TEXT NOT NULL,
            model TEXT NOT NULL CHECK(model IN ('Same restaurant','Multi-restaurant')),
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            area TEXT NOT NULL,
            deadline TEXT NOT NULL,
            delivery_fee REAL NOT NULL,
            min_subtotal REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pool_id INTEGER NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            subtotal REAL NOT NULL DEFAULT 0,
            items TEXT NOT NULL DEFAULT '',
            access_key_hash TEXT,
            paid INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_members_pool ON members(pool_id);
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pool_id INTEGER NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
            member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
            sender_name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('user','system')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            event_key TEXT,
            UNIQUE(pool_id, event_key)
        );
        CREATE INDEX IF NOT EXISTS idx_chat_pool_created ON chat_messages(pool_id, id);
        """)
        _migrate_columns(db, "members", {"access_key_hash": "TEXT", "paid": "INTEGER NOT NULL DEFAULT 0"})
        _migrate_columns(db, "pools", {"status": "TEXT NOT NULL DEFAULT 'open'", "deadline_notified": "INTEGER NOT NULL DEFAULT 0"})
        if db.execute("SELECT COUNT(*) FROM pools").fetchone()[0] == 0:
            now = datetime.now()
            samples = [
                ("Lunch crew", "Aarav", "Green Bowl", "Same restaurant", 12.9718, 77.5948, "Central", (now+timedelta(minutes=34)).isoformat(timespec="minutes"), 48, 180),
                ("Dinner nearby", "Mira", "Any restaurant", "Multi-restaurant", 12.9742, 77.6010, "Central", (now+timedelta(minutes=47)).isoformat(timespec="minutes"), 60, 220),
                ("Campus snacks", "Dev", "Pizza Corner", "Same restaurant", 12.9355, 77.6245, "South Campus", (now+timedelta(minutes=28)).isoformat(timespec="minutes"), 42, 150),
            ]
            for name, creator, restaurant, model, lat, lon, area, deadline, fee, minimum in samples:
                cur = db.execute("INSERT INTO pools(name,creator,restaurant,model,latitude,longitude,area,deadline,delivery_fee,min_subtotal,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (name, creator, restaurant, model, lat, lon, area, deadline, fee, minimum, now.isoformat(timespec="minutes")))
                db.execute("INSERT INTO members(pool_id,name,subtotal,items) VALUES(?,?,?,?)", (cur.lastrowid, creator, 265, "Demo meal"))
        # Close expired open pools and record their deadline notification once.
        expired = db.execute("SELECT id FROM pools WHERE deadline<=? AND deadline_notified=0", (datetime.now().isoformat(timespec="minutes"),)).fetchall()
        for row in expired:
            _system_message(db, row["id"], "This pool reached its closing deadline. New orders are closed.", f"deadline:{row['id']}")
            db.execute("UPDATE pools SET deadline_notified=1, status=CASE WHEN status='open' THEN 'closed' ELSE status END WHERE id=?", (row["id"],))


def list_pools():
    with connect() as db:
        return db.execute("""SELECT p.*, COUNT(m.id) AS member_count, COALESCE(SUM(m.subtotal),0) AS total_subtotal
                            FROM pools p LEFT JOIN members m ON m.pool_id=p.id
                            WHERE p.deadline > ? AND p.status='open' GROUP BY p.id ORDER BY p.deadline""", (datetime.now().isoformat(timespec="minutes"),)).fetchall()


def list_chat_pools():
    with connect() as db:
        return db.execute("SELECT id, name, status, deadline FROM pools ORDER BY id DESC").fetchall()


def get_pool(pool_id: int):
    with connect() as db:
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        members = db.execute("SELECT * FROM members WHERE pool_id=? ORDER BY id", (pool_id,)).fetchall()
    return pool, members


def create_pool(name, creator, restaurant, model, latitude, longitude, area, deadline, fee, minimum, items="", subtotal=0):
    access_key = secrets.token_urlsafe(24)
    with connect() as db:
        cur = db.execute("INSERT INTO pools(name,creator,restaurant,model,latitude,longitude,area,deadline,delivery_fee,min_subtotal,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (name, creator, restaurant, model, latitude, longitude, area, deadline.isoformat(timespec="minutes"), fee, minimum, datetime.now().isoformat(timespec="minutes")))
        pool_id = cur.lastrowid
        member = db.execute("INSERT INTO members(pool_id,name,subtotal,items,access_key_hash) VALUES(?,?,?,?,?)", (pool_id, creator, subtotal, items, _hash_key(access_key)))
        member_id = member.lastrowid
        _system_message(db, pool_id, f"{creator} opened this pool.", f"opened:{pool_id}")
        _system_message(db, pool_id, f"{creator} joined the pool.", f"joined:{member_id}")
        if items.strip():
            _system_message(db, pool_id, f"{creator} added {items.strip()} (₹{float(subtotal):.2f}).", f"item:{member_id}:initial")
        return pool_id, member_id, access_key


def add_order(pool_id: int, name: str, items: str, subtotal: float):
    access_key = secrets.token_urlsafe(24)
    with connect() as db:
        pool = db.execute("SELECT status, deadline FROM pools WHERE id=?", (pool_id,)).fetchone()
        if not pool or pool["status"] != "open" or pool["deadline"] <= datetime.now().isoformat(timespec="minutes"):
            raise ValueError("This pool is no longer accepting orders.")
        member = db.execute("INSERT INTO members(pool_id,name,subtotal,items,access_key_hash) VALUES(?,?,?,?,?)", (pool_id, name.strip(), subtotal, items.strip(), _hash_key(access_key)))
        member_id = member.lastrowid
        _system_message(db, pool_id, f"{name.strip()} joined the pool.", f"joined:{member_id}")
        _system_message(db, pool_id, f"{name.strip()} added {items.strip()} (₹{float(subtotal):.2f}).", f"item:{member_id}:initial")
        return member_id, access_key


def authenticate_chat_member(pool_id: int, name: str, access_key: str):
    if not isinstance(access_key, str) or len(access_key) > 200:
        return None
    with connect() as db:
        rows = db.execute("SELECT id FROM members WHERE pool_id=? AND lower(name)=lower(?)", (pool_id, name.strip())).fetchall()
        for row in rows:
            try:
                member = _require_member(db, pool_id, row["id"], access_key)
                return member["id"]
            except PermissionError:
                continue
        return None


def get_chat_snapshot(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        _require_member(db, pool_id, member_id, access_key)
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        if pool and not pool["deadline_notified"] and pool["deadline"] <= datetime.now().isoformat(timespec="minutes"):
            _system_message(db, pool_id, "This pool reached its closing deadline. New orders are closed.", f"deadline:{pool_id}")
            db.execute("UPDATE pools SET deadline_notified=1, status=CASE WHEN status='open' THEN 'closed' ELSE status END WHERE id=?", (pool_id,))
            pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        members = db.execute("SELECT id,name,items,subtotal,paid FROM members WHERE pool_id=? ORDER BY id", (pool_id,)).fetchall()
        messages = db.execute("SELECT id,member_id,sender_name,kind,content,created_at FROM chat_messages WHERE pool_id=? ORDER BY id", (pool_id,)).fetchall()
        return pool, members, messages


def send_chat_message(pool_id: int, member_id: int, access_key: str, content: str):
    if not isinstance(content, str):
        raise ValueError("Message must be text.")
    content = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", content).strip()
    if not content or len(content) > 1200:
        raise ValueError("Enter a message between 1 and 1,200 characters.")
    sensitive_label = re.search(r"\b(password|passcode|otp|one[- ]time code|cvv|cvc|upi pin|card number)\b", content, re.IGNORECASE)
    card_like_number = re.search(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", content)
    long_secret = re.search(r"(?<!\S)[A-Za-z0-9_-]{32,}(?!\S)", content)
    if sensitive_label or card_like_number or long_secret:
        raise ValueError("This message looks like it may contain a payment secret or access key. Remove it before sending.")
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        db.execute("INSERT INTO chat_messages(pool_id,member_id,sender_name,kind,content,created_at) VALUES(?,?,?,'user',?,?)",
                   (pool_id, member_id, member["name"], content, datetime.now().isoformat(timespec="seconds")))


def remove_order(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        if member["items"] or member["subtotal"]:
            db.execute("UPDATE members SET items='', subtotal=0 WHERE id=? AND pool_id=?", (member_id, pool_id))
            _system_message(db, pool_id, f"{member['name']} removed their food selection.", f"item-removed:{member_id}:{datetime.now().timestamp()}")


def update_order_selection(pool_id: int, member_id: int, access_key: str, items: str, subtotal: float):
    items = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(items)).strip()
    if not items or len(items) > 300 or float(subtotal) <= 0:
        raise ValueError("Enter food selections up to 300 characters and a subtotal above zero.")
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        action = "updated" if member["items"] or member["subtotal"] else "added"
        db.execute("UPDATE members SET items=?, subtotal=? WHERE id=? AND pool_id=?", (items, float(subtotal), member_id, pool_id))
        _system_message(db, pool_id, f"{member['name']} {action} their food selection: {items} (₹{float(subtotal):.2f}).",
                        f"item-update:{member_id}:{datetime.now().timestamp()}")


def mark_payment_complete(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        updated = db.execute("UPDATE members SET paid=1 WHERE id=? AND pool_id=? AND paid=0", (member_id, pool_id)).rowcount
        if updated:
            _system_message(db, pool_id, f"{member['name']} marked payment complete (demo). No payment details were collected.", f"paid:{member_id}")


def change_pool_status(pool_id: int, member_id: int, access_key: str, status: str):
    allowed = {"confirmed", "preparing", "ready", "delivered"}
    if status not in allowed:
        raise ValueError("Unsupported order status.")
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        pool = db.execute("SELECT status FROM pools WHERE id=?", (pool_id,)).fetchone()
        if not pool or pool["status"] == "closed":
            raise ValueError("A closed pool cannot change order status.")
        if pool["status"] == status:
            return
        db.execute("UPDATE pools SET status=? WHERE id=?", (status, pool_id))
        text = "The combined order was confirmed." if status == "confirmed" else f"Order status changed to {status}."
        _system_message(db, pool_id, f"{member['name']}: {text}", f"status:{pool_id}:{status}:{datetime.now().timestamp()}")


def leave_pool(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        _system_message(db, pool_id, f"{member['name']} left the pool.", f"left:{member_id}")
        db.execute("DELETE FROM members WHERE id=? AND pool_id=?", (member_id, pool_id))


def list_member_orders(name: str):
    """Return orders for the entered display name; this prototype has no accounts."""
    with connect() as db:
        return db.execute("""SELECT m.id AS member_id, m.name, m.items, m.subtotal,
                                   p.id AS pool_id, p.name AS pool_name, p.restaurant,
                                   p.model, p.area, p.deadline, p.delivery_fee, p.status,
                                   p.latitude, p.longitude
                            FROM members m JOIN pools p ON p.id=m.pool_id
                            WHERE lower(m.name)=lower(?) ORDER BY p.deadline DESC""", (name.strip(),)).fetchall()
