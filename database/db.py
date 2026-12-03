"""
AgriMitra Database Access & Transaction Layer.

Supports:
- MySQL (Production): Uses native row-level locks (`SELECT ... FOR UPDATE`) when a MySQL
  driver (`pymysql` or `mysql.connector`) is installed and `DB_BACKEND=mysql`.
- SQLite (Development / Isolated Testing): Strips MySQL-only `FOR UPDATE` clauses and
  instead serializes write transactions using a process-level mutex + SQLite `BEGIN IMMEDIATE`
  with WAL journal mode (`busy_timeout = 10000ms`) and `PRAGMA foreign_keys = ON`.
  Limitation: SQLite `BEGIN IMMEDIATE` supports single-host concurrency cleanly, whereas
  multi-worker or multi-host production deployments must use MySQL (`DB_BACKEND=mysql`).
"""

import logging
import os
import re
import shutil
import sqlite3
import threading
from datetime import datetime

from flask import has_app_context, current_app
from config import Config

logger = logging.getLogger("agrimitra.db")

_SQLITE_WRITE_LOCK = threading.RLock()
_INITIALIZED_SQLITE_PATHS = set()
_INIT_LOCK = threading.Lock()


def _active_setting(name, default=None):
    if has_app_context() and name in current_app.config:
        return current_app.config.get(name, default)
    return getattr(Config, name, default)


class SQLiteCursorWrapper:
    """Wraps SQLite cursor to match dictionary-based parameterized cursor interface."""

    def __init__(self, cursor):
        self._cursor = cursor

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def execute(self, query, args=()):
        sql = query.replace("%s", "?")
        # SQLite does not support `FOR UPDATE`; write concurrency is enforced via `begin_write()`
        sql = re.sub(r"\s+FOR\s+UPDATE\b", "", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\bNOW\(\)", "CURRENT_TIMESTAMP", sql, flags=re.IGNORECASE)
        sql = re.sub(
            r"DATE_FORMAT\(([^,]+),\s*'[^']+'\)",
            r"strftime('%H:%M', \1)",
            sql,
            flags=re.IGNORECASE,
        )
        sql = sql.replace("%%", "%")
        return self._cursor.execute(sql, args)

    def fetchone(self):
        row = self._cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        rows = self._cursor.fetchall()
        return [dict(r) for r in rows]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._cursor.close()


class SQLiteConnWrapper:
    """Wraps SQLite connection with explicit serialized write-transaction locking."""

    backend = "sqlite"

    def __init__(self, conn):
        self._conn = conn
        self._conn.row_factory = sqlite3.Row
        self._write_locked = False

    def cursor(self):
        return SQLiteCursorWrapper(self._conn.cursor())

    def begin_write(self):
        """Acquire serialized write transaction (`BEGIN IMMEDIATE`) before mutating rows."""
        if not self._write_locked:
            _SQLITE_WRITE_LOCK.acquire()
            self._write_locked = True
        self._conn.execute("BEGIN IMMEDIATE")

    def commit(self):
        try:
            self._conn.commit()
        finally:
            self._release_write_lock()

    def rollback(self):
        try:
            if self._conn.in_transaction:
                self._conn.rollback()
        finally:
            self._release_write_lock()

    def _release_write_lock(self):
        if self._write_locked:
            self._write_locked = False
            try:
                _SQLITE_WRITE_LOCK.release()
            except RuntimeError:
                pass

    def close(self):
        try:
            self._release_write_lock()
        finally:
            self._conn.close()


class MySQLConnWrapper:
    """Thin wrapper normalizing `begin_write()` across MySQL drivers."""

    backend = "mysql"

    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return self._conn.cursor()

    def begin_write(self):
        # Under MySQL InnoDB with autocommit=False, `SELECT ... FOR UPDATE` acquires row locks
        try:
            self._conn.begin()
        except AttributeError:
            cur = self._conn.cursor()
            cur.execute("START TRANSACTION")
            cur.close()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


DEFAULT_CATALOG_ITEMS = [
    ("CAT-POT-01", "Fresh Potatoes (Kufri Pukhraj)", "vegetables", 30.0, "kg", 5000.0, "buyer_catalog"),
    ("CAT-TOM-02", "Desi Farm Tomatoes", "vegetables", 40.0, "kg", 5000.0, "buyer_catalog"),
    ("CAT-ONN-03", "Nashik Red Onions", "vegetables", 28.0, "kg", 5000.0, "buyer_catalog"),
    ("CAT-MNG-04", "Ratnagiri Alphonso Mangoes", "fruits", 180.0, "kg", 2000.0, "buyer_catalog"),
    ("CAT-WHT-05", "Sharbati Golden Whole Wheat", "grains", 45.0, "kg", 8000.0, "buyer_catalog"),
    ("CAT-CHN-06", "Desi Chana (Bengal Gram)", "pulses", 85.0, "kg", 3000.0, "buyer_catalog"),
    ("CAT-ORG-07", "Nagpur Fresh Sweet Oranges", "fruits", 70.0, "kg", 2500.0, "buyer_catalog"),
    ("CAT-OIL-08", "Pure Kachi Ghani Mustard Oil", "other", 160.0, "L", 1200.0, "buyer_catalog"),
    ("CAT-HNY-09", "Raw Wild Forest Honey", "other", 320.0, "500g", 800.0, "buyer_catalog"),
    ("FLS-WHT-01", "Premium Wheat (Mandi Flash Sale)", "grains", 25.0, "kg", 5000.0, "mandi_flash"),
    ("FLS-CHN-02", "Desi Chana (Mandi Flash Sale)", "pulses", 46.0, "kg", 2400.0, "mandi_flash"),
    ("FLS-POT-03", "Fresh Potatoes (Mandi Flash Sale)", "vegetables", 20.0, "kg", 3200.0, "mandi_flash"),
]


def _seed_catalog_defaults(cur):
    for sku, name, cat, price, unit, stock, src in DEFAULT_CATALOG_ITEMS:
        cur.execute(
            """
            INSERT OR IGNORE INTO buyer_catalog
            (sku, product_name, category, price_per_unit, unit, stock_qty, source_type, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
            """,
            (sku, name, cat, price, unit, stock, src),
        )


def _table_columns(cur, table_name):
    cur.execute(f"PRAGMA table_info({table_name})")
    return {row[1] for row in cur.fetchall()}


def _backup_sqlite_before_migration(db_path):
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return None
    backup_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"pre_migration_{ts}.db")
    shutil.copy2(db_path, backup_path)
    logger.info("Created SQLite backup prior to migration: %s", backup_path)
    return backup_path


def _create_sqlite_tables_and_migrate(conn, db_path):
    statements = [
        """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT,
            state TEXT,
            district TEXT,
            preferred_language TEXT DEFAULT 'en',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS farmers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            kisan_id TEXT UNIQUE NOT NULL,
            farm_location TEXT,
            primary_crops TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS fpos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            fpo_code TEXT UNIQUE NOT NULL,
            fpo_name TEXT NOT NULL,
            reg_number TEXT,
            warehouse_location TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS buyers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            buyer_code TEXT UNIQUE NOT NULL,
            delivery_address TEXT,
            pincode TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS wholesalers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            wholesaler_code TEXT UNIQUE NOT NULL,
            business_name TEXT NOT NULL,
            license_no TEXT,
            city TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS distributors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            distributor_code TEXT UNIQUE NOT NULL,
            business_name TEXT NOT NULL,
            business_type TEXT,
            city TEXT,
            storage_capacity TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS delivery_agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            agent_code TEXT UNIQUE NOT NULL,
            vehicle_type TEXT,
            vehicle_number TEXT,
            status TEXT DEFAULT 'available',
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS produce (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            farmer_id INTEGER NOT NULL,
            crop_name TEXT NOT NULL,
            variety TEXT,
            quantity REAL NOT NULL,
            unit TEXT DEFAULT 'kg',
            expected_price REAL NOT NULL,
            location TEXT,
            status TEXT DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (farmer_id) REFERENCES farmers(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS farmer_requirements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            req_code TEXT UNIQUE NOT NULL,
            farmer_id INTEGER NOT NULL,
            produce_id INTEGER,
            crop_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT DEFAULT 'kg',
            pickup_location TEXT NOT NULL,
            destination_location TEXT NOT NULL,
            pickup_window TEXT,
            notes TEXT,
            compensation REAL DEFAULT 0.0,
            trip_distance_km REAL DEFAULT 0.0,
            delivery_agent_id INTEGER,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            accepted_at TIMESTAMP,
            delivered_at TIMESTAMP,
            FOREIGN KEY (farmer_id) REFERENCES farmers(id) ON DELETE CASCADE,
            FOREIGN KEY (produce_id) REFERENCES produce(id) ON DELETE SET NULL,
            FOREIGN KEY (delivery_agent_id) REFERENCES delivery_agents(id) ON DELETE SET NULL
        )""",
        """CREATE TABLE IF NOT EXISTS auctions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lot_code TEXT UNIQUE NOT NULL,
            fpo_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            category TEXT DEFAULT 'grains',
            description TEXT,
            quality_grade TEXT DEFAULT 'A',
            quality_specs TEXT,
            quantity REAL NOT NULL,
            unit TEXT DEFAULT 'kg',
            starting_price REAL NOT NULL,
            min_increment REAL DEFAULT 0.50,
            current_highest_bid REAL NOT NULL,
            current_highest_bidder_id INTEGER,
            highest_bidder_user_id INTEGER,
            start_time TIMESTAMP NOT NULL,
            end_time TIMESTAMP NOT NULL,
            status TEXT DEFAULT 'active',
            winner_id INTEGER,
            winner_user_id INTEGER,
            image_url TEXT,
            hub_location TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (fpo_id) REFERENCES fpos(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS bids (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            auction_id INTEGER NOT NULL,
            distributor_id INTEGER NOT NULL,
            bidder_user_id INTEGER,
            bidder_tag TEXT NOT NULL,
            bid_amount REAL NOT NULL,
            bid_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_code TEXT UNIQUE NOT NULL,
            user_id INTEGER,
            buyer_id INTEGER,
            distributor_id INTEGER,
            auction_id INTEGER,
            fpo_id INTEGER,
            farmer_id INTEGER,
            product_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT DEFAULT 'kg',
            price_per_unit REAL NOT NULL,
            total_amount REAL NOT NULL,
            status TEXT DEFAULT 'pending_payment',
            payment_status TEXT DEFAULT 'awaiting_payment',
            payment_reference TEXT,
            delivery_address TEXT,
            items_json TEXT,
            idempotency_key TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL,
            FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE SET NULL
        )""",
        """CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            type TEXT DEFAULT 'info',
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )""",
        """CREATE TABLE IF NOT EXISTS buyer_catalog (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT UNIQUE NOT NULL,
            product_name TEXT NOT NULL,
            category TEXT DEFAULT 'vegetables',
            price_per_unit REAL NOT NULL,
            unit TEXT DEFAULT 'kg',
            stock_qty REAL DEFAULT 1000.0,
            source_type TEXT DEFAULT 'buyer_catalog',
            status TEXT DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS delivery_agent_locations (
            agent_id INTEGER PRIMARY KEY,
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            speed_kmh REAL DEFAULT 0.0,
            heading TEXT DEFAULT 'Unknown',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (agent_id) REFERENCES delivery_agents(id) ON DELETE CASCADE
        )""",
    ]

    cur = conn.cursor()
    for stmt in statements:
        cur.execute(stmt)

    # Check if additive migrations are needed on pre-existing databases
    migrations = [
        ("auctions", "highest_bidder_user_id", "ALTER TABLE auctions ADD COLUMN highest_bidder_user_id INTEGER"),
        ("auctions", "winner_user_id", "ALTER TABLE auctions ADD COLUMN winner_user_id INTEGER"),
        ("bids", "bidder_user_id", "ALTER TABLE bids ADD COLUMN bidder_user_id INTEGER"),
        ("orders", "user_id", "ALTER TABLE orders ADD COLUMN user_id INTEGER"),
        ("orders", "idempotency_key", "ALTER TABLE orders ADD COLUMN idempotency_key TEXT"),
        ("orders", "payment_reference", "ALTER TABLE orders ADD COLUMN payment_reference TEXT"),
    ]

    pending_alters = []
    cols_cache = {}
    for tbl, col, alter_sql in migrations:
        if tbl not in cols_cache:
            cols_cache[tbl] = _table_columns(cur, tbl)
        if col not in cols_cache[tbl]:
            pending_alters.append(alter_sql)

    if pending_alters:
        _backup_sqlite_before_migration(db_path)
        for alter_sql in pending_alters:
            cur.execute(alter_sql)

    # Ensure performance & uniqueness indexes exist
    index_statements = [
        "CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)",
        "CREATE INDEX IF NOT EXISTS idx_auctions_status ON auctions(status)",
        "CREATE INDEX IF NOT EXISTS idx_bids_auction ON bids(auction_id, bid_amount DESC)",
        "CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders(buyer_id)",
        "CREATE INDEX IF NOT EXISTS idx_orders_dist ON orders(distributor_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_idem ON orders(idempotency_key) WHERE idempotency_key IS NOT NULL",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_auction_unique ON orders(auction_id) WHERE auction_id IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read)",
    ]
    for idx_sql in index_statements:
        cur.execute(idx_sql)

    cur.execute(
        """
        UPDATE auctions
        SET highest_bidder_user_id = (
            SELECT user_id FROM distributors WHERE id = auctions.current_highest_bidder_id
        )
        WHERE highest_bidder_user_id IS NULL AND current_highest_bidder_id IS NOT NULL
        """
    )

    _seed_catalog_defaults(cur)
    conn.commit()


def _connect_mysql():
    host = _active_setting("MYSQL_HOST", "localhost")
    port = int(_active_setting("MYSQL_PORT", 3306))
    user = _active_setting("MYSQL_USER", "root")
    password = _active_setting("MYSQL_PASSWORD", "")
    database = _active_setting("MYSQL_DATABASE", "agrimitra_db")

    try:
        import pymysql
        import pymysql.cursors

        raw = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            charset="utf8mb4",
            autocommit=False,
            cursorclass=pymysql.cursors.DictCursor,
        )
        return MySQLConnWrapper(raw)
    except ImportError:
        try:
            import mysql.connector

            raw = mysql.connector.connect(
                host=host,
                port=port,
                user=user,
                password=password,
                database=database,
                autocommit=False,
            )
            return MySQLConnWrapper(raw)
        except ImportError as exc:
            raise RuntimeError(
                "DB_BACKEND is set to 'mysql' but neither 'pymysql' nor 'mysql-connector-python' is installed."
            ) from exc


def get_db_connection():
    """
    Returns an initialized database connection matching the active Config backend.
    - Production / `DB_BACKEND=mysql`: MySQL connection with `FOR UPDATE` support.
    - Development / Testing / `DB_BACKEND=sqlite`: WAL SQLite connection with `BEGIN IMMEDIATE` write locking.
    """
    backend = (_active_setting("DB_BACKEND", "sqlite") or "sqlite").strip().lower()
    if backend == "mysql":
        return _connect_mysql()

    db_path = os.path.abspath(_active_setting("SQLITE_DB_PATH", Config.SQLITE_DB_PATH))
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    raw_conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False, isolation_level=None)
    raw_conn.execute("PRAGMA foreign_keys = ON")
    raw_conn.execute("PRAGMA busy_timeout = 10000")
    raw_conn.execute("PRAGMA journal_mode = WAL")

    with _INIT_LOCK:
        if db_path not in _INITIALIZED_SQLITE_PATHS:
            _create_sqlite_tables_and_migrate(raw_conn, db_path)
            _INITIALIZED_SQLITE_PATHS.add(db_path)

    return SQLiteConnWrapper(raw_conn)


# Backwards-compatible alias retained for legacy imports
get_mysql_connection = get_db_connection


def reset_sqlite_init_cache(db_path=None):
    with _INIT_LOCK:
        if db_path:
            _INITIALIZED_SQLITE_PATHS.discard(os.path.abspath(db_path))
        else:
            _INITIALIZED_SQLITE_PATHS.clear()


def query_db(query, args=(), one=False, conn=None):
    """Executes a SELECT query and returns row(s) as dictionaries."""
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    try:
        with conn.cursor() as cursor:
            cursor.execute(query, args)
            rv = cursor.fetchall()
            return (rv[0] if rv else None) if one else rv
    finally:
        if close_conn:
            conn.close()


def execute_db(query, args=(), commit=True, conn=None):
    """Executes an INSERT, UPDATE, or DELETE statement. Returns lastrowid or rowcount."""
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    try:
        if commit and getattr(conn, "backend", None) == "sqlite":
            conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute(query, args)
            last_id = cursor.lastrowid
            rowcount = cursor.rowcount
            if commit:
                conn.commit()
            return last_id if last_id else rowcount
    except Exception:
        if commit:
            conn.rollback()
        raise
    finally:
        if close_conn:
            conn.close()


def execute_script(sql_script, conn=None):
    """Executes a multi-statement SQL script within the configured connection."""
    close_conn = False
    if conn is None:
        conn = get_db_connection()
        close_conn = True

    try:
        if getattr(conn, "backend", None) == "sqlite":
            conn._conn.executescript(sql_script)
            conn.commit()
        else:
            with conn.cursor() as cursor:
                for stmt in [s.strip() for s in sql_script.split(";") if s.strip()]:
                    cursor.execute(stmt)
                conn.commit()
    finally:
        if close_conn:
            conn.close()
