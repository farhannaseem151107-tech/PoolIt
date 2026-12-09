"""SQLite storage and a small, clearly synthetic demo dataset."""
from __future__ import annotations

import sqlite3
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "poolit.db"
try:
    PAYMENT_WINDOW_MINUTES = max(1, int(os.environ.get("POOLIT_PAYMENT_WINDOW_MINUTES", "3")))
except ValueError:
    PAYMENT_WINDOW_MINUTES = 3
SOLO_WAIT_MINUTES = 10
SOLO_RETRY_MINUTES = 5


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _participation_times(now=None):
    now = now or datetime.now()
    return (now.isoformat(timespec="seconds"),
            (now + timedelta(minutes=PAYMENT_WINDOW_MINUTES)).isoformat(timespec="seconds"),
            (now + timedelta(minutes=SOLO_WAIT_MINUTES)).isoformat(timespec="seconds"))


def _require_member(db, pool_id: int, member_id: int, access_key: str):
    if not isinstance(access_key, str) or not access_key or len(access_key) > 200:
        raise PermissionError("A valid pool member access key is required.")
    row = db.execute("SELECT access_key_hash FROM members WHERE id=? AND pool_id=?", (member_id, pool_id)).fetchone()
    if not row or not row["access_key_hash"] or not hmac.compare_digest(row["access_key_hash"], _hash_key(access_key)):
        raise PermissionError("This chat is available only to the matching pool member with their access key.")
    member = db.execute("SELECT * FROM members WHERE id=? AND pool_id=?", (member_id, pool_id)).fetchone()
    if "participation_status" in member.keys() and member["participation_status"] != "Joined":
        raise PermissionError("This participation has ended and can no longer access the pool.")
    return member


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
            created_at TEXT NOT NULL,
            address TEXT NOT NULL DEFAULT '',
            arrival_time TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            deadline_notified INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pool_id INTEGER NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            subtotal REAL NOT NULL DEFAULT 0,
            items TEXT NOT NULL DEFAULT '',
            access_key_hash TEXT,
            paid INTEGER NOT NULL DEFAULT 0,
            max_arrival_time TEXT,
            address TEXT NOT NULL DEFAULT '',
            participation_status TEXT NOT NULL DEFAULT 'Joined',
            payment_status TEXT NOT NULL DEFAULT 'Payment Pending',
            joined_at TEXT,
            payment_due_at TEXT,
            solo_offer_after TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_members_pool ON members(pool_id);
        CREATE TABLE IF NOT EXISTS restaurants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            cuisine TEXT NOT NULL,
            description TEXT NOT NULL,
            area TEXT NOT NULL,
            rating REAL NOT NULL,
            eta_minutes INTEGER NOT NULL,
            artwork TEXT NOT NULL,
            available INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS menu_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            price REAL NOT NULL CHECK(price>=0),
            category TEXT NOT NULL,
            artwork TEXT NOT NULL,
            featured INTEGER NOT NULL DEFAULT 0,
            available INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_menu_restaurant_category ON menu_items(restaurant_id, category, available);
        CREATE TABLE IF NOT EXISTS member_menu_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
            menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
            quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 20),
            unit_price REAL NOT NULL CHECK(unit_price>=0),
            UNIQUE(member_id, menu_item_id)
        );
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
        CREATE TABLE IF NOT EXISTS solo_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL UNIQUE REFERENCES members(id),
            pool_id INTEGER NOT NULL REFERENCES pools(id),
            restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
            restaurant_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            food_subtotal REAL NOT NULL,
            delivery_fee REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS solo_order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            solo_order_id INTEGER NOT NULL REFERENCES solo_orders(id) ON DELETE CASCADE,
            menu_item_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );
        """)
        _migrate_columns(db, "members", {"access_key_hash": "TEXT", "paid": "INTEGER NOT NULL DEFAULT 0", "max_arrival_time": "TEXT", "address": "TEXT NOT NULL DEFAULT ''", "participation_status": "TEXT NOT NULL DEFAULT 'Joined'", "payment_status": "TEXT NOT NULL DEFAULT 'Payment Pending'", "joined_at": "TEXT", "payment_due_at": "TEXT", "solo_offer_after": "TEXT"})
        _migrate_columns(db, "pools", {"address": "TEXT NOT NULL DEFAULT ''", "arrival_time": "TEXT", "status": "TEXT NOT NULL DEFAULT 'open'", "deadline_notified": "INTEGER NOT NULL DEFAULT 0"})
        _migrate_columns(db, "restaurants", {"available": "INTEGER NOT NULL DEFAULT 1"})
        _seed_catalog(db)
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
                joined_at, payment_due_at, solo_offer_after = _participation_times(now)
                db.execute("INSERT INTO members(pool_id,name,subtotal,items,paid,participation_status,payment_status,joined_at,payment_due_at,solo_offer_after) VALUES(?,?,?, ?,1,'Joined','Paid',?,?,?)",
                           (cur.lastrowid, creator, 265, "Demo meal", joined_at, payment_due_at, solo_offer_after))
        migration_now = datetime.now()
        for member in db.execute("SELECT id,paid,joined_at,payment_due_at,solo_offer_after FROM members WHERE joined_at IS NULL OR payment_due_at IS NULL OR solo_offer_after IS NULL").fetchall():
            joined_at = member["joined_at"] or migration_now.isoformat(timespec="seconds")
            due_at = member["payment_due_at"] or (migration_now + timedelta(minutes=PAYMENT_WINDOW_MINUTES)).isoformat(timespec="seconds")
            solo_at = member["solo_offer_after"] or (datetime.fromisoformat(joined_at) + timedelta(minutes=SOLO_WAIT_MINUTES)).isoformat(timespec="seconds")
            payment_status = "Paid" if member["paid"] else "Payment Pending"
            db.execute("UPDATE members SET joined_at=?,payment_due_at=?,solo_offer_after=?,payment_status=CASE WHEN joined_at IS NULL THEN ? ELSE payment_status END WHERE id=?",
                       (joined_at, due_at, solo_at, payment_status, member["id"]))
        # Give legacy pools a transparent demo ETA so recommendations can enforce it.
        for row in db.execute("SELECT id,deadline FROM pools WHERE arrival_time IS NULL").fetchall():
            arrival = datetime.fromisoformat(row["deadline"]) + timedelta(minutes=45)
            db.execute("UPDATE pools SET arrival_time=? WHERE id=?", (arrival.isoformat(timespec="minutes"), row["id"]))
        db.execute("UPDATE members SET max_arrival_time=(SELECT arrival_time FROM pools WHERE pools.id=members.pool_id) WHERE max_arrival_time IS NULL")
        # Close expired open pools and record their deadline notification once.
        expired = db.execute("SELECT id FROM pools WHERE deadline<=? AND deadline_notified=0", (datetime.now().isoformat(timespec="minutes"),)).fetchall()
        for row in expired:
            _system_message(db, row["id"], "This pool reached its closing deadline. New orders are closed.", f"deadline:{row['id']}")
            db.execute("UPDATE pools SET deadline_notified=1, status=CASE WHEN status='open' THEN 'closed' ELSE status END WHERE id=?", (row["id"],))


def _seed_catalog(db):
    restaurants = [
        ("Green Bowl", "Fresh bowls", "Bright, filling meals made for busy lunch breaks.", "Central", 4.7, 28, "🥗"),
        ("Pizza Corner", "Wood-fired pizza", "Hand-stretched classics and shareable sides.", "Central", 4.6, 32, "🍕"),
        ("Spice Route", "Indian comfort food", "Slow-cooked favorites, biryani and warm breads.", "South Campus", 4.8, 35, "🍛"),
        ("Burger Barn", "Burgers and fries", "Smash burgers, crispy sides and cool drinks.", "North Park", 4.5, 30, "🍔"),
    ]
    menu = {
        "Green Bowl": [
            ("Starters", "Chilli Paneer Bites", "Crisp paneer, peppers and a tangy glaze.", 169, "🧀", False),
            ("Main Course", "Paneer Grain Bowl", "Grilled paneer, brown rice and greens.", 229, "🥗", True),
            ("Biryani", "Veg Dum Biryani", "Fragrant basmati with garden vegetables.", 245, "🍚", False),
            ("Beverages", "Mango Lassi", "Chilled yogurt blended with mango.", 89, "🥭", False),
            ("Desserts", "Chocolate Mousse", "Silky cocoa mousse in a small cup.", 99, "🍫", False),
        ],
        "Pizza Corner": [
            ("Starters", "Garlic Knots", "Oven-baked knots with garlic herb butter.", 119, "🥖", False),
            ("Pizza", "Farmhouse Pizza", "Bell pepper, onion, mushroom and mozzarella.", 249, "🍕", True),
            ("Pizza", "Classic Margherita", "Tomato, basil and melted mozzarella.", 219, "🍕", False),
            ("Beverages", "Fresh Lemon Soda", "Lemon, soda and a pinch of salt.", 79, "🍋", False),
            ("Desserts", "Tiramisu Cup", "Coffee-soaked sponge with creamy layers.", 139, "🍰", False),
        ],
        "Spice Route": [
            ("Starters", "Paneer Tikka", "Char-grilled paneer with mint chutney.", 189, "🍢", False),
            ("Main Course", "Butter Chicken Meal", "Creamy tomato curry with basmati rice.", 329, "🍛", False),
            ("Biryani", "Chicken Dum Biryani", "Layered basmati, chicken and warming spices.", 299, "🍗", True),
            ("Beverages", "Masala Chaas", "Cooling spiced buttermilk.", 59, "🥛", False),
            ("Desserts", "Gulab Jamun", "Two soft milk dumplings in cardamom syrup.", 89, "🍮", False),
        ],
        "Burger Barn": [
            ("Starters", "Loaded Fries", "Golden fries with house seasoning.", 149, "🍟", False),
            ("Burgers", "Smoky BBQ Burger", "Grilled patty, smoky sauce and crisp lettuce.", 259, "🍔", True),
            ("Burgers", "Classic Veg Burger", "Crispy veggie patty with pickles.", 189, "🍔", False),
            ("Beverages", "Cold Coffee", "Chilled coffee with a creamy finish.", 119, "🥤", False),
            ("Desserts", "Warm Brownie", "Fudgy chocolate brownie.", 99, "🍪", False),
        ],
    }
    if db.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0] == 0:
        for name, cuisine, description, area, rating, eta, artwork in restaurants:
            rid = db.execute("INSERT INTO restaurants(name,cuisine,description,area,rating,eta_minutes,artwork) VALUES(?,?,?,?,?,?,?)",
                             (name, cuisine, description, area, rating, eta, artwork)).lastrowid
            for category, item, details, price, image, featured in menu[name]:
                db.execute("INSERT INTO menu_items(restaurant_id,name,description,price,category,artwork,featured) VALUES(?,?,?,?,?,?,?)",
                           (rid, item, details, price, category, image, int(featured)))


def list_pools():
    with connect() as db:
        return db.execute("""SELECT p.*, COUNT(m.id) AS member_count, COALESCE(SUM(m.subtotal),0) AS total_subtotal
                            FROM pools p LEFT JOIN members m ON m.pool_id=p.id AND m.participation_status='Joined'
                            WHERE p.deadline > ? AND p.status='open' GROUP BY p.id ORDER BY p.deadline""", (datetime.now().isoformat(timespec="minutes"),)).fetchall()


def list_chat_pools():
    with connect() as db:
        return db.execute("SELECT id, name, status, deadline FROM pools ORDER BY id DESC").fetchall()


MENU_CATEGORIES = ["Recommended", "Starters", "Main Course", "Biryani", "Pizza", "Burgers", "Beverages", "Desserts"]


def get_restaurants(area: str | None = None):
    with connect() as db:
        if area:
            rows = db.execute("SELECT * FROM restaurants WHERE area=? ORDER BY rating DESC,name", (area,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM restaurants ORDER BY rating DESC,name").fetchall()
        return rows


def get_restaurant(restaurant_id: int):
    with connect() as db:
        return db.execute("SELECT * FROM restaurants WHERE id=?", (restaurant_id,)).fetchone()


def get_menu_items(restaurant_id: int, category: str | None = None):
    with connect() as db:
        if category == "Recommended":
            return db.execute("SELECT * FROM menu_items WHERE restaurant_id=? AND featured=1 AND available=1 ORDER BY name", (restaurant_id,)).fetchall()
        if category:
            return db.execute("SELECT * FROM menu_items WHERE restaurant_id=? AND category=? AND available=1 ORDER BY name", (restaurant_id, category)).fetchall()
        return db.execute("SELECT * FROM menu_items WHERE restaurant_id=? AND available=1 ORDER BY category,name", (restaurant_id,)).fetchall()


def get_cart_details(cart: dict[int, int]):
    if not cart:
        return []
    normalized = {int(item_id): int(quantity) for item_id, quantity in cart.items()}
    ids = [item_id for item_id, quantity in normalized.items() if quantity > 0]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    with connect() as db:
        rows = db.execute(f"SELECT mi.*, r.name AS restaurant_name FROM menu_items mi JOIN restaurants r ON r.id=mi.restaurant_id WHERE mi.id IN ({placeholders}) AND mi.available=1", ids).fetchall()
    return [{**dict(row), "quantity": normalized[row["id"]], "line_total": float(row["price"]) * normalized[row["id"]]} for row in rows]


def get_pool(pool_id: int):
    with connect() as db:
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        members = db.execute("SELECT * FROM members WHERE pool_id=? AND participation_status='Joined' ORDER BY id", (pool_id,)).fetchall()
    return pool, members


def create_pool(name, creator, restaurant, model, latitude, longitude, area, deadline, fee, minimum, items="", subtotal=0, *, address="", arrival_time=None, cart=None):
    arrival_time = arrival_time or (deadline + timedelta(minutes=45))
    if arrival_time <= deadline:
        raise ValueError("Expected arrival must be later than the pool joining deadline.")
    access_key = secrets.token_urlsafe(24)
    with connect() as db:
        cur = db.execute("INSERT INTO pools(name,creator,restaurant,model,latitude,longitude,area,deadline,delivery_fee,min_subtotal,created_at,address,arrival_time) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, creator, restaurant, model, latitude, longitude, area, deadline.isoformat(timespec="minutes"), fee, minimum, datetime.now().isoformat(timespec="minutes"), address.strip(), arrival_time.isoformat(timespec="minutes")))
        pool_id = cur.lastrowid
        joined_at, payment_due_at, solo_offer_after = _participation_times()
        member = db.execute("INSERT INTO members(pool_id,name,subtotal,items,access_key_hash,max_arrival_time,address,participation_status,payment_status,joined_at,payment_due_at,solo_offer_after) VALUES(?,?,?,?,?,?,?,'Joined','Payment Pending',?,?,?)", (pool_id, creator, subtotal, items, _hash_key(access_key), arrival_time.isoformat(timespec="minutes"), address.strip(), joined_at, payment_due_at, solo_offer_after))
        member_id = member.lastrowid
        if cart is not None:
            if not cart:
                raise ValueError("Add at least one menu item before creating a pool.")
            _replace_member_cart(db, pool_id, member_id, cart)
            member = db.execute("SELECT * FROM members WHERE id=?", (member_id,)).fetchone()
            items = member["items"]
            subtotal = member["subtotal"]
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
        joined_at, payment_due_at, solo_offer_after = _participation_times()
        member = db.execute("INSERT INTO members(pool_id,name,subtotal,items,access_key_hash,participation_status,payment_status,joined_at,payment_due_at,solo_offer_after) VALUES(?,?,?,?,?,'Joined','Payment Pending',?,?,?)", (pool_id, name.strip(), subtotal, items.strip(), _hash_key(access_key), joined_at, payment_due_at, solo_offer_after))
        member_id = member.lastrowid
        _system_message(db, pool_id, f"{name.strip()} joined the pool.", f"joined:{member_id}")
        _system_message(db, pool_id, f"{name.strip()} added {items.strip()} (₹{float(subtotal):.2f}).", f"item:{member_id}:initial")
        return member_id, access_key


def join_pool(pool_id: int, name: str, cart: dict[int, int], address: str, max_arrival_time: datetime):
    access_key = secrets.token_urlsafe(24)
    with connect() as db:
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        if not pool or pool["status"] != "open" or pool["deadline"] <= datetime.now().isoformat(timespec="minutes"):
            raise ValueError("This pool is no longer accepting members.")
        if not cart:
            raise ValueError("Add at least one food item before joining.")
        arrival = datetime.fromisoformat(pool["arrival_time"])
        if arrival > max_arrival_time:
            raise ValueError("This pool is expected to arrive after your latest acceptable time.")
        joined_at, payment_due_at, solo_offer_after = _participation_times()
        member = db.execute("INSERT INTO members(pool_id,name,subtotal,items,access_key_hash,max_arrival_time,address,participation_status,payment_status,joined_at,payment_due_at,solo_offer_after) VALUES(?,?,0,'',?, ?,?,'Joined','Payment Pending',?,?,?)",
                            (pool_id, name.strip(), _hash_key(access_key), max_arrival_time.isoformat(timespec="minutes"), address.strip(), joined_at, payment_due_at, solo_offer_after))
        member_id = member.lastrowid
        _replace_member_cart(db, pool_id, member_id, cart)
        _system_message(db, pool_id, f"{name.strip()} joined the pool.", f"joined:{member_id}")
        member_row = db.execute("SELECT items,subtotal FROM members WHERE id=?", (member_id,)).fetchone()
        _system_message(db, pool_id, f"{name.strip()} added {member_row['items']} (₹{member_row['subtotal']:.2f}).", f"item:{member_id}:initial")
        return member_id, access_key


def _replace_member_cart(db, pool_id: int, member_id: int, cart: dict[int, int]):
    pool = db.execute("SELECT model,restaurant FROM pools WHERE id=?", (pool_id,)).fetchone()
    validated = []
    for raw_id, raw_qty in cart.items():
        item_id, quantity = int(raw_id), int(raw_qty)
        if quantity < 0 or quantity > 20:
            raise ValueError("Choose a quantity between 0 and 20.")
        if quantity == 0:
            continue
        row = db.execute("SELECT mi.id,mi.name,mi.price,r.name AS restaurant_name FROM menu_items mi JOIN restaurants r ON r.id=mi.restaurant_id WHERE mi.id=? AND mi.available=1", (item_id,)).fetchone()
        if not row:
            raise ValueError("A selected menu item is no longer available.")
        if pool["model"] == "Same restaurant" and row["restaurant_name"] != pool["restaurant"]:
            raise ValueError("Same-restaurant pools only accept items from their selected restaurant.")
        validated.append((row, quantity))
    db.execute("DELETE FROM member_menu_items WHERE member_id=?", (member_id,))
    for row, quantity in validated:
        db.execute("INSERT INTO member_menu_items(member_id,menu_item_id,quantity,unit_price) VALUES(?,?,?,?)",
                   (member_id, row["id"], quantity, row["price"]))
    total = sum(float(row["price"]) * quantity for row, quantity in validated)
    summary = ", ".join(f"{row['name']} × {quantity}" for row, quantity in validated)
    db.execute("UPDATE members SET subtotal=?,items=? WHERE id=? AND pool_id=?", (round(total, 2), summary, member_id, pool_id))


def get_member_cart(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        _require_member(db, pool_id, member_id, access_key)
        rows = db.execute("SELECT menu_item_id,quantity FROM member_menu_items WHERE member_id=? ORDER BY id", (member_id,)).fetchall()
        return {row["menu_item_id"]: row["quantity"] for row in rows}


def save_member_cart(pool_id: int, member_id: int, access_key: str, cart: dict[int, int]):
    process_expired_participants()
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        if member["payment_status"] != "Payment Pending":
            raise ValueError("Your order can no longer be changed after payment is completed.")
        if member["payment_due_at"] and member["payment_due_at"] <= datetime.now().isoformat(timespec="seconds"):
            _expire_participants(db, pool_id=pool_id)
            db.commit()
            raise ValueError("Your payment window expired. Rejoin the pool to reserve food again.")
        pool = db.execute("SELECT status,deadline FROM pools WHERE id=?", (pool_id,)).fetchone()
        if not pool or pool["status"] != "open" or pool["deadline"] <= datetime.now().isoformat(timespec="minutes"):
            raise ValueError("This pool is no longer accepting order changes.")
        old_rows = db.execute("SELECT menu_item_id,quantity FROM member_menu_items WHERE member_id=?", (member_id,)).fetchall()
        old_cart = {row["menu_item_id"]: row["quantity"] for row in old_rows}
        _replace_member_cart(db, pool_id, member_id, cart)
        changed_ids = set(old_cart) | {int(item_id) for item_id in cart}
        for item_id in changed_ids:
            before, after = old_cart.get(item_id, 0), int(cart.get(item_id, 0))
            if before == after:
                continue
            item = db.execute("SELECT name FROM menu_items WHERE id=?", (item_id,)).fetchone()
            item_name = item["name"] if item else "menu item"
            if after > before:
                event = f"{member['name']} added {item_name} (quantity {after})."
                marker = "added"
            else:
                event = f"{member['name']} removed {item_name} (quantity {after})."
                marker = "removed"
            _system_message(db, pool_id, event, f"cart:{member_id}:{item_id}:{marker}:{datetime.now().timestamp()}")
        updated = db.execute("SELECT items,subtotal FROM members WHERE id=?", (member_id,)).fetchone()
        _system_message(db, pool_id, f"{member['name']}'s food total is now ₹{updated['subtotal']:.2f}.", f"cart-total:{member_id}:{datetime.now().timestamp()}")


def get_member_menu_lines(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        _require_member(db, pool_id, member_id, access_key)
        return db.execute("""SELECT mmi.menu_item_id,mmi.quantity,mmi.unit_price,mi.name,mi.description,mi.artwork,mi.category,r.name AS restaurant_name
                             FROM member_menu_items mmi JOIN menu_items mi ON mi.id=mmi.menu_item_id JOIN restaurants r ON r.id=mi.restaurant_id
                             WHERE mmi.member_id=? ORDER BY mi.name""", (member_id,)).fetchall()


def _expire_participants(db, now=None, pool_id=None):
    now = now or datetime.now()
    query = "SELECT id,pool_id,name FROM members WHERE participation_status='Joined' AND payment_status='Payment Pending' AND payment_due_at<=?"
    params = [now.isoformat(timespec="seconds")]
    if pool_id is not None:
        query += " AND pool_id=?"
        params.append(pool_id)
    expired = db.execute(query, params).fetchall()
    for member in expired:
        updated = db.execute("UPDATE members SET participation_status='Expired',payment_status='Expired',paid=0,subtotal=0,items='' WHERE id=? AND participation_status='Joined' AND payment_status='Payment Pending'", (member["id"],)).rowcount
        if updated:
            db.execute("DELETE FROM member_menu_items WHERE member_id=?", (member["id"],))
            _system_message(db, member["pool_id"], f"{member['name']}'s payment window expired. Their reserved food was released and delivery shares were recalculated.", f"expired:{member['id']}")
    return len(expired)


def process_expired_participants():
    """Expire unpaid reservations by persisted wall-clock deadline."""
    with connect() as db:
        return _expire_participants(db)


def get_solo_order_offer(pool_id: int, member_id: int, access_key: str):
    """Return the member's persisted wait choice and whether solo conversion is feasible."""
    process_expired_participants()
    with connect() as db:
        return _solo_order_offer_db(db, pool_id, member_id, access_key)


def _solo_order_offer_db(db, pool_id: int, member_id: int, access_key: str):
    member = _require_member(db, pool_id, member_id, access_key)
    pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
    if not pool or member["participation_status"] != "Joined":
        return {"due": False, "eligible": False, "reason": "This participation is no longer active."}
    if pool["status"] in {"confirmed", "preparing", "ready", "delivered"}:
        return {"due": False, "eligible": False, "reason": "The group order is already confirmed."}
    active = db.execute("SELECT COUNT(*) AS count,COALESCE(SUM(subtotal),0) AS subtotal,SUM(CASE WHEN payment_status='Payment Pending' THEN 1 ELSE 0 END) AS pending FROM members WHERE pool_id=? AND participation_status='Joined'", (pool_id,)).fetchone()
    if active["count"] and not active["pending"] and active["subtotal"] >= pool["min_subtotal"]:
        return {"due": False, "eligible": False, "reason": "The group has enough paid orders to proceed."}
    due = member["solo_offer_after"]
    if not due or datetime.fromisoformat(due) > datetime.now():
        return {"due": False, "eligible": False, "reason": "Your wait period is still active."}
    lines = db.execute("""SELECT mmi.menu_item_id,mmi.quantity,mmi.unit_price,mi.name,mi.available,mi.restaurant_id,r.name AS restaurant_name,r.available AS restaurant_available
                          FROM member_menu_items mmi JOIN menu_items mi ON mi.id=mmi.menu_item_id
                          LEFT JOIN restaurants r ON r.id=mi.restaurant_id WHERE mmi.member_id=? ORDER BY mmi.id""", (member_id,)).fetchall()
    if not lines:
        return {"due": True, "eligible": False, "reason": "Your saved food selection is empty."}
    restaurant_ids = {line["restaurant_id"] for line in lines}
    if len(restaurant_ids) != 1 or any(not line["available"] or not line["restaurant_name"] or not line["restaurant_available"] for line in lines):
        return {"due": True, "eligible": False, "reason": "Your selected restaurant or a food item is no longer available for a solo order."}
    return {"due": True, "eligible": True, "restaurant_id": lines[0]["restaurant_id"],
            "restaurant": lines[0]["restaurant_name"], "items": lines,
            "food_subtotal": float(member["subtotal"]), "delivery_fee": float(pool["delivery_fee"]),
            "solo_offer_after": due}


def continue_waiting(pool_id: int, member_id: int, access_key: str):
    process_expired_participants()
    with connect() as db:
        offer = _solo_order_offer_db(db, pool_id, member_id, access_key)
        if not offer["due"]:
            raise ValueError("The wait choice is not available yet.")
        due = (datetime.now() + timedelta(minutes=SOLO_RETRY_MINUTES)).isoformat(timespec="seconds")
        db.execute("UPDATE members SET solo_offer_after=? WHERE id=? AND pool_id=? AND participation_status='Joined'", (due, member_id, pool_id))
        return due


def convert_to_solo_order(pool_id: int, member_id: int, access_key: str):
    """Atomically snapshot an available single-restaurant cart into one solo order."""
    process_expired_participants()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        member = _require_member(db, pool_id, member_id, access_key)
        existing = db.execute("SELECT id FROM solo_orders WHERE member_id=?", (member_id,)).fetchone()
        if existing:
            return existing["id"]
        offer = _solo_order_offer_db(db, pool_id, member_id, access_key)
        if not offer["due"] or not offer["eligible"]:
            raise ValueError(offer["reason"])
        created_at = datetime.now().isoformat(timespec="seconds")
        order = db.execute("INSERT INTO solo_orders(member_id,pool_id,restaurant_id,restaurant_name,created_at,food_subtotal,delivery_fee) VALUES(?,?,?,?,?,?,?)",
                           (member_id, pool_id, offer["restaurant_id"], offer["restaurant"], created_at, offer["food_subtotal"], offer["delivery_fee"]))
        solo_order_id = order.lastrowid
        db.executemany("INSERT INTO solo_order_items(solo_order_id,menu_item_id,item_name,quantity,unit_price) VALUES(?,?,?,?,?)",
                       [(solo_order_id, line["menu_item_id"], line["name"], line["quantity"], line["unit_price"]) for line in offer["items"]])
        group_payment_status = "Refund Pending" if member["payment_status"] == "Paid" else "Cancelled"
        db.execute("UPDATE members SET participation_status='Solo Order',payment_status=?,paid=0,subtotal=0,items='' WHERE id=? AND pool_id=?", (group_payment_status, member_id, pool_id))
        db.execute("DELETE FROM member_menu_items WHERE member_id=?", (member_id,))
        _system_message(db, pool_id, f"{member['name']} switched to a solo order from {offer['restaurant']}. Their group reservation was released and delivery shares were recalculated. Group demo payment status: {group_payment_status}; no real refund or payment was processed.", f"solo:{member_id}")
        return solo_order_id


def get_solo_order_for_member(member_id: int):
    with connect() as db:
        return db.execute("SELECT * FROM solo_orders WHERE member_id=?", (member_id,)).fetchone()


def get_solo_order_items(solo_order_id: int):
    with connect() as db:
        return db.execute("SELECT item_name,quantity,unit_price FROM solo_order_items WHERE solo_order_id=? ORDER BY id", (solo_order_id,)).fetchall()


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
    process_expired_participants()
    with connect() as db:
        _require_member(db, pool_id, member_id, access_key)
        pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        if pool and not pool["deadline_notified"] and pool["deadline"] <= datetime.now().isoformat(timespec="minutes"):
            _system_message(db, pool_id, "This pool reached its closing deadline. New orders are closed.", f"deadline:{pool_id}")
            db.execute("UPDATE pools SET deadline_notified=1, status=CASE WHEN status='open' THEN 'closed' ELSE status END WHERE id=?", (pool_id,))
            pool = db.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone()
        members = db.execute("SELECT id,name,items,subtotal,paid,participation_status,payment_status,joined_at,payment_due_at FROM members WHERE pool_id=? ORDER BY id", (pool_id,)).fetchall()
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
        if member["payment_status"] != "Paid" and member["payment_status"] != "Payment Pending":
            raise PermissionError("This participation is no longer active in the pool chat.")
        db.execute("INSERT INTO chat_messages(pool_id,member_id,sender_name,kind,content,created_at) VALUES(?,?,?,'user',?,?)",
                   (pool_id, member_id, member["name"], content, datetime.now().isoformat(timespec="seconds")))


def remove_order(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        if member["payment_status"] != "Payment Pending":
            raise ValueError("Food selections cannot be removed after demo payment is completed.")
        if member["items"] or member["subtotal"]:
            db.execute("DELETE FROM member_menu_items WHERE member_id=?", (member_id,))
            db.execute("UPDATE members SET items='', subtotal=0 WHERE id=? AND pool_id=?", (member_id, pool_id))
            _system_message(db, pool_id, f"{member['name']} removed their food selection.", f"item-removed:{member_id}:{datetime.now().timestamp()}")


def update_order_selection(pool_id: int, member_id: int, access_key: str, items: str, subtotal: float):
    items = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(items)).strip()
    if not items or len(items) > 300 or float(subtotal) <= 0:
        raise ValueError("Enter food selections up to 300 characters and a subtotal above zero.")
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        if member["payment_status"] != "Payment Pending":
            raise ValueError("Food selections cannot be changed after demo payment is completed.")
        action = "updated" if member["items"] or member["subtotal"] else "added"
        db.execute("UPDATE members SET items=?, subtotal=? WHERE id=? AND pool_id=?", (items, float(subtotal), member_id, pool_id))
        _system_message(db, pool_id, f"{member['name']} {action} their food selection: {items} (₹{float(subtotal):.2f}).",
                        f"item-update:{member_id}:{datetime.now().timestamp()}")


def mark_payment_complete(pool_id: int, member_id: int, access_key: str):
    process_expired_participants()
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        if member["payment_status"] != "Payment Pending":
            raise ValueError("This demo payment is no longer pending.")
        if member["payment_due_at"] <= datetime.now().isoformat(timespec="seconds"):
            _expire_participants(db, pool_id=pool_id)
            db.commit()
            raise ValueError("Your payment window expired. The food reservation was released.")
        updated = db.execute("UPDATE members SET paid=1,payment_status='Paid' WHERE id=? AND pool_id=? AND paid=0 AND participation_status='Joined' AND payment_status='Payment Pending'", (member_id, pool_id)).rowcount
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
        if status in {"confirmed", "preparing", "ready", "delivered"}:
            required, pending = db.execute("SELECT COUNT(*),SUM(CASE WHEN payment_status!='Paid' THEN 1 ELSE 0 END) FROM members WHERE pool_id=? AND participation_status='Joined'", (pool_id,)).fetchone()
            if not required or pending:
                raise ValueError("The combined order needs at least one active participant, and everyone must complete demo payment before order status can advance.")
        if pool["status"] == status:
            return
        db.execute("UPDATE pools SET status=? WHERE id=?", (status, pool_id))
        text = "The combined order was confirmed." if status == "confirmed" else f"Order status changed to {status}."
        _system_message(db, pool_id, f"{member['name']}: {text}", f"status:{pool_id}:{status}:{datetime.now().timestamp()}")


def leave_pool(pool_id: int, member_id: int, access_key: str):
    with connect() as db:
        member = _require_member(db, pool_id, member_id, access_key)
        payment_status = "Refund Pending" if member["payment_status"] == "Paid" else "Cancelled"
        db.execute("UPDATE members SET participation_status='Cancelled',payment_status=?,paid=0,subtotal=0,items='' WHERE id=? AND pool_id=?", (payment_status, member_id, pool_id))
        db.execute("DELETE FROM member_menu_items WHERE member_id=?", (member_id,))
        _system_message(db, pool_id, f"{member['name']} cancelled their participation ({payment_status}). Their food reservation was released and delivery shares were recalculated. No real payment or refund was processed.", f"cancelled:{member_id}")


def list_member_orders(name: str):
    """Return orders for the entered display name; this prototype has no accounts."""
    with connect() as db:
        return db.execute("""SELECT m.id AS member_id, m.name, m.items, m.subtotal,
                                   p.id AS pool_id, p.name AS pool_name, p.restaurant,
                                   p.model, p.area, p.deadline, p.delivery_fee, p.status,
                                   p.latitude, p.longitude,p.arrival_time,p.address AS pool_address,
                                   m.paid,m.max_arrival_time,m.address AS member_address,
                                   m.participation_status,m.payment_status,m.joined_at,m.payment_due_at,m.solo_offer_after,
                                   so.id AS solo_order_id,so.restaurant_name AS solo_restaurant,so.food_subtotal AS solo_food_subtotal,so.delivery_fee AS solo_delivery_fee
                            FROM members m JOIN pools p ON p.id=m.pool_id LEFT JOIN solo_orders so ON so.member_id=m.id
                            WHERE lower(m.name)=lower(?) ORDER BY p.deadline DESC""", (name.strip(),)).fetchall()
