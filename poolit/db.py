"""SQLite storage and a small, clearly synthetic demo dataset."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "poolit.db"


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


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
            items TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_members_pool ON members(pool_id);
        """)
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


def list_pools():
    with connect() as db:
        return db.execute("""SELECT p.*, COUNT(m.id) AS member_count, COALESCE(SUM(m.subtotal),0) AS total_subtotal
                            FROM pools p LEFT JOIN members m ON m.pool_id=p.id
                            WHERE p.deadline > ? GROUP BY p.id ORDER BY p.deadline""", (datetime.now().isoformat(timespec="minutes"),)).fetchall()


def get_pool(pool_id: int):
    with connect() as db:
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        members = db.execute("SELECT * FROM members WHERE pool_id=? ORDER BY id", (pool_id,)).fetchall()
    return pool, members


def create_pool(name, creator, restaurant, model, latitude, longitude, area, deadline, fee, minimum, items="", subtotal=0):
    with connect() as db:
        cur = db.execute("INSERT INTO pools(name,creator,restaurant,model,latitude,longitude,area,deadline,delivery_fee,min_subtotal,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (name, creator, restaurant, model, latitude, longitude, area, deadline.isoformat(timespec="minutes"), fee, minimum, datetime.now().isoformat(timespec="minutes")))
        pool_id = cur.lastrowid
        db.execute("INSERT INTO members(pool_id,name,subtotal,items) VALUES(?,?,?,?)", (pool_id, creator, subtotal, items))
        return pool_id


def add_order(pool_id: int, name: str, items: str, subtotal: float):
    with connect() as db:
        db.execute("INSERT INTO members(pool_id,name,subtotal,items) VALUES(?,?,?,?)", (pool_id, name.strip(), subtotal, items.strip()))


def list_member_orders(name: str):
    """Return orders for the entered display name; this prototype has no accounts."""
    with connect() as db:
        return db.execute("""SELECT m.id AS member_id, m.name, m.items, m.subtotal,
                                   p.id AS pool_id, p.name AS pool_name, p.restaurant,
                                   p.model, p.area, p.deadline, p.delivery_fee,
                                   p.latitude, p.longitude
                            FROM members m JOIN pools p ON p.id=m.pool_id
                            WHERE lower(m.name)=lower(?) ORDER BY p.deadline DESC""", (name.strip(),)).fetchall()
