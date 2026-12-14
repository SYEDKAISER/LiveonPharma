"""SQLite database schema, migrations, stock movements, seed data, and CRUD operations."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from calculator import calculate_invoice

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get("LIVEON_DB_PATH") or os.path.join(BASE_DIR, "data", "liveon_billing.db")


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session(db_path: str = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(c["name"] == column for c in cols)


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Safely upgrade existing databases with new stock, manufacturer, and settings columns."""
    if not _column_exists(conn, "settings", "allow_negative_stock"):
        conn.execute("ALTER TABLE settings ADD COLUMN allow_negative_stock INTEGER NOT NULL DEFAULT 1")
    if not _column_exists(conn, "medicines", "manufacturer_name"):
        conn.execute("ALTER TABLE medicines ADD COLUMN manufacturer_name TEXT NOT NULL DEFAULT ''")
    if not _column_exists(conn, "medicine_batches", "stock_qty"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN stock_qty REAL NOT NULL DEFAULT 0")
    if not _column_exists(conn, "medicine_batches", "low_stock_threshold"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN low_stock_threshold REAL NOT NULL DEFAULT 10")
    if not _column_exists(conn, "medicine_batches", "manufacturer_id"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN manufacturer_id INTEGER")
    if not _column_exists(conn, "medicine_batches", "manufacturer_name"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN manufacturer_name TEXT NOT NULL DEFAULT ''")
    if not _column_exists(conn, "medicine_batches", "supplier_bill_no"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN supplier_bill_no TEXT NOT NULL DEFAULT ''")
    if not _column_exists(conn, "medicine_batches", "received_date"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN received_date TEXT NOT NULL DEFAULT ''")
    if not _column_exists(conn, "medicine_batches", "purchase_rate"):
        conn.execute("ALTER TABLE medicine_batches ADD COLUMN purchase_rate REAL")


def init_db(db_path: str = DEFAULT_DB_PATH, seed_sample: bool = True) -> None:
    """Create tables if needed, run migrations, and seed initial sample data."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                full_name TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'staff',
                password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                must_change_password INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                company_name TEXT NOT NULL,
                company_subtitle TEXT NOT NULL DEFAULT '',
                address_line1 TEXT NOT NULL DEFAULT '',
                address_line2 TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                dl_no TEXT NOT NULL DEFAULT '',
                gstin TEXT NOT NULL DEFAULT '',
                signatory_for TEXT NOT NULL DEFAULT '',
                signatory_label TEXT NOT NULL DEFAULT 'Authorized Signatory',
                next_invoice_number INTEGER NOT NULL DEFAULT 524,
                allow_negative_stock INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                address_line1 TEXT NOT NULL DEFAULT '',
                address_line2 TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                dl_no TEXT NOT NULL DEFAULT '',
                gstin TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS manufacturers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                address TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                dl_no TEXT NOT NULL DEFAULT '',
                gstin TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS medicines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                hsn_code TEXT NOT NULL DEFAULT '',
                unit TEXT NOT NULL DEFAULT 'BOX',
                default_sgst REAL NOT NULL DEFAULT 2.5,
                default_cgst REAL NOT NULL DEFAULT 2.5,
                default_rate REAL NOT NULL DEFAULT 0,
                manufacturer_name TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS medicine_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE CASCADE,
                batch_no TEXT NOT NULL,
                mrp REAL NOT NULL DEFAULT 0,
                rev_mrp REAL,
                expiry_date TEXT NOT NULL DEFAULT '',
                default_rate REAL,
                stock_qty REAL NOT NULL DEFAULT 0,
                low_stock_threshold REAL NOT NULL DEFAULT 10,
                manufacturer_id INTEGER REFERENCES manufacturers(id) ON DELETE SET NULL,
                manufacturer_name TEXT NOT NULL DEFAULT '',
                supplier_bill_no TEXT NOT NULL DEFAULT '',
                received_date TEXT NOT NULL DEFAULT '',
                purchase_rate REAL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(medicine_id, batch_no)
            );

            CREATE TABLE IF NOT EXISTS purchase_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_number TEXT NOT NULL,
                receipt_date TEXT NOT NULL,
                manufacturer_id INTEGER REFERENCES manufacturers(id) ON DELETE SET NULL,
                manufacturer_name TEXT NOT NULL,
                manufacturer_gstin TEXT NOT NULL DEFAULT '',
                subtotal REAL NOT NULL DEFAULT 0,
                total_gst REAL NOT NULL DEFAULT 0,
                total_amount REAL NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS purchase_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_id INTEGER NOT NULL REFERENCES purchase_receipts(id) ON DELETE CASCADE,
                medicine_id INTEGER REFERENCES medicines(id) ON DELETE SET NULL,
                batch_id INTEGER REFERENCES medicine_batches(id) ON DELETE SET NULL,
                particular TEXT NOT NULL,
                batch_no TEXT NOT NULL DEFAULT '',
                mrp REAL NOT NULL DEFAULT 0,
                rev_mrp REAL,
                expiry_date TEXT NOT NULL DEFAULT '',
                qty REAL NOT NULL DEFAULT 0,
                free_qty REAL NOT NULL DEFAULT 0,
                unit TEXT NOT NULL DEFAULT 'BOX',
                purchase_rate REAL NOT NULL DEFAULT 0,
                gst_rate REAL NOT NULL DEFAULT 5.0,
                line_total REAL NOT NULL DEFAULT 0,
                gst_amount REAL NOT NULL DEFAULT 0,
                total_amount REAL NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS stock_movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER REFERENCES medicine_batches(id) ON DELETE SET NULL,
                medicine_id INTEGER REFERENCES medicines(id) ON DELETE SET NULL,
                particular TEXT NOT NULL DEFAULT '',
                batch_no TEXT NOT NULL DEFAULT '',
                change_qty REAL NOT NULL,
                balance_after REAL NOT NULL DEFAULT 0,
                movement_type TEXT NOT NULL,
                reference TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT NOT NULL UNIQUE,
                invoice_date TEXT NOT NULL,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                customer_name TEXT NOT NULL,
                customer_address1 TEXT NOT NULL DEFAULT '',
                customer_address2 TEXT NOT NULL DEFAULT '',
                customer_phone TEXT NOT NULL DEFAULT '',
                customer_dl_no TEXT NOT NULL DEFAULT '',
                customer_gstin TEXT NOT NULL DEFAULT '',
                subtotal REAL NOT NULL DEFAULT 0,
                total_cgst REAL NOT NULL DEFAULT 0,
                total_sgst REAL NOT NULL DEFAULT 0,
                total_value INTEGER NOT NULL DEFAULT 0,
                amount_in_words TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS invoice_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
                line_order INTEGER NOT NULL,
                medicine_id INTEGER REFERENCES medicines(id) ON DELETE SET NULL,
                batch_id INTEGER REFERENCES medicine_batches(id) ON DELETE SET NULL,
                particular TEXT NOT NULL,
                batch_no TEXT NOT NULL DEFAULT '',
                hsn_code TEXT NOT NULL DEFAULT '',
                qty REAL NOT NULL DEFAULT 0,
                unit TEXT NOT NULL DEFAULT 'BOX',
                bonus REAL NOT NULL DEFAULT 0,
                mrp REAL NOT NULL DEFAULT 0,
                rev_mrp REAL,
                expiry_date TEXT NOT NULL DEFAULT '',
                rate REAL NOT NULL DEFAULT 0,
                line_total REAL NOT NULL DEFAULT 0,
                sgst_rate REAL NOT NULL DEFAULT 2.5,
                sgst_amount REAL NOT NULL DEFAULT 0,
                cgst_rate REAL NOT NULL DEFAULT 2.5,
                cgst_amount REAL NOT NULL DEFAULT 0,
                total_amount REAL NOT NULL DEFAULT 0
            );
            """
        )

        _apply_migrations(conn)

        row = conn.execute("SELECT id FROM settings WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO settings (
                    id, company_name, company_subtitle, address_line1, address_line2,
                    phone, dl_no, gstin, signatory_for, signatory_label, next_invoice_number,
                    allow_negative_stock
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    "M/S Liveon Pharmaceutical",
                    "Pharmaceutical Distributor,",
                    "Sokalipora, Rajouri Kadal,",
                    "Srinagar-190002",
                    "(+91) 7006724578",
                    "SW 11/372/373",
                    "01ANYPK3643G1ZX",
                    "For Liveon Pharmaceutical Distributors",
                    "Authorized Signatory",
                    524,
                    1,
                ),
            )

        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count == 0:
            conn.execute(
                """
                INSERT INTO users (username, full_name, role, password_hash, is_active, must_change_password)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("admin", "Administrator", "admin", hash_password("admin123"), 1, 1),
            )

        if seed_sample:
            _seed_sample_data_if_empty(conn)


def _record_stock_movement(
    conn: sqlite3.Connection,
    batch_id: Optional[int],
    medicine_id: Optional[int],
    particular: str,
    batch_no: str,
    change_qty: float,
    balance_after: float,
    movement_type: str,
    reference: str = "",
    notes: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO stock_movements (
            batch_id, medicine_id, particular, batch_no,
            change_qty, balance_after, movement_type, reference, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            medicine_id,
            particular,
            batch_no,
            float(change_qty),
            float(balance_after),
            movement_type,
            reference,
            notes,
        ),
    )


def _seed_sample_data_if_empty(conn: sqlite3.Connection) -> None:
    has_customers = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    has_medicines = conn.execute("SELECT COUNT(*) FROM medicines").fetchone()[0]
    has_invoices = conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
    if has_customers or has_medicines or has_invoices:
        return

    cur = conn.execute(
        """
        INSERT INTO customers (name, address_line1, address_line2, phone, dl_no, gstin)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "DEE-TEE ENTERPRISES",
            "Near Masjid Ummul Khair-Bismillah Market,",
            "Sopore-01 JK Baramulla.",
            "9419024051",
            "JKBRA-102454/55",
            "01AAGFD7762A1ZY",
        ),
    )
    customer_id = cur.lastrowid

    # Seed a default pharmaceutical manufacturer
    mfg_cur = conn.execute(
        """
        INSERT INTO manufacturers (name, address, phone, dl_no, gstin)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            "Liveon Formulations Pvt. Ltd.",
            "Industrial Estate, Baddi, HP",
            "01795-244100",
            "HP-MFG-2024/118",
            "02AABCL1234F1Z2",
        ),
    )
    mfg_id = mfg_cur.lastrowid
    mfg_name = "Liveon Formulations Pvt. Ltd."

    # (name, hsn, unit, sgst, cgst, rate, batch_no, mrp, rev_mrp, expiry, qty, bonus, opening_stock)
    sample_medicines = [
        ("ELZI-D TAB", "30049099", "BOX", 2.5, 2.5, 563.20, "YT4480", 840, None, "Feb-28", 40, 8, 150),
        ("ELZI-M TAB", "30049099", "BOX", 2.5, 2.5, 838.09, "LH-GT26808B", 1250, None, "Apr-28", 20, 4, 120),
        ("ELZOLIV-40 TAB", "30049099", "BOX", 2.5, 2.5, 925.25, "LH-GT261137B", 1380, None, "Jul-28", 20, 4, 100),
        ("LIVCORT 12", "30049099", "BOX", 2.5, 2.5, 0.0, "AYT050102", 2400, 2250, "Apr-27", 6, 0, 60),
        ("LIVPANTA-DSR CAP", "30049039", "BOX", 2.5, 2.5, 0.0, "LH-GC26129A", 1210, None, "Feb-28", 20, 0, 100),
        ("MOBIVAS GB CAP", "21069099", "BOX", 2.5, 2.5, 0.0, "BELC-26042", 1980, None, "Sep-27", 15, 0, 80),
    ]

    invoice_items_payload: List[Dict[str, Any]] = []
    for name, hsn, unit, sgst, cgst, rate, batch_no, mrp, rev_mrp, expiry, qty, bonus, opening_stock in sample_medicines:
        mcur = conn.execute(
            """
            INSERT INTO medicines (name, hsn_code, unit, default_sgst, default_cgst, default_rate, manufacturer_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (name, hsn, unit, sgst, cgst, rate, mfg_name),
        )
        med_id = mcur.lastrowid
        remaining_stock = opening_stock - (qty + bonus)
        bcur = conn.execute(
            """
            INSERT INTO medicine_batches (
                medicine_id, batch_no, mrp, rev_mrp, expiry_date, default_rate,
                stock_qty, low_stock_threshold, manufacturer_id, manufacturer_name, supplier_bill_no, received_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (med_id, batch_no, mrp, rev_mrp, expiry, rate, remaining_stock, 15, mfg_id, mfg_name, "MFG-OPENING", "01-11-2026"),
        )
        batch_id = bcur.lastrowid
        _record_stock_movement(
            conn,
            batch_id,
            med_id,
            name,
            batch_no,
            opening_stock,
            opening_stock,
            "PURCHASE",
            f"{mfg_name} (MFG-OPENING)",
            "Initial manufacturer batch stock",
        )
        _record_stock_movement(
            conn,
            batch_id,
            med_id,
            name,
            batch_no,
            -(qty + bonus),
            remaining_stock,
            "SALE",
            "Invoice #523",
            f"Qty {qty} + Bonus {bonus}",
        )
        invoice_items_payload.append(
            {
                "medicine_id": med_id,
                "batch_id": batch_id,
                "particular": name,
                "batch_no": batch_no,
                "hsn_code": hsn,
                "qty": qty,
                "unit": unit,
                "bonus": bonus,
                "mrp": mrp,
                "rev_mrp": rev_mrp,
                "expiry_date": expiry,
                "rate": rate,
                "sgst_rate": sgst,
                "cgst_rate": cgst,
            }
        )

    calc = calculate_invoice(invoice_items_payload)
    icur = conn.execute(
        """
        INSERT INTO invoices (
            invoice_number, invoice_date, customer_id, customer_name,
            customer_address1, customer_address2, customer_phone, customer_dl_no, customer_gstin,
            subtotal, total_cgst, total_sgst, total_value, amount_in_words, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "523",
            "08-11-2026",
            customer_id,
            "DEE-TEE ENTERPRISES",
            "Near Masjid Ummul Khair-Bismillah Market,",
            "Sopore-01 JK Baramulla.",
            "9419024051",
            "JKBRA-102454/55",
            "01AAGFD7762A1ZY",
            calc["subtotal"],
            calc["total_cgst"],
            calc["total_sgst"],
            calc["total_value"],
            calc["amount_in_words"],
            "Sample seeded GST invoice",
        ),
    )
    invoice_id = icur.lastrowid
    _insert_invoice_items(conn, invoice_id, calc["items"])


def _insert_invoice_items(
    conn: sqlite3.Connection, invoice_id: int, items: List[Dict[str, Any]]
) -> None:
    for idx, it in enumerate(items, start=1):
        conn.execute(
            """
            INSERT INTO invoice_items (
                invoice_id, line_order, medicine_id, batch_id, particular,
                batch_no, hsn_code, qty, unit, bonus, mrp, rev_mrp,
                expiry_date, rate, line_total, sgst_rate, sgst_amount,
                cgst_rate, cgst_amount, total_amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                invoice_id,
                idx,
                it.get("medicine_id"),
                it.get("batch_id"),
                it["particular"],
                it.get("batch_no", ""),
                it.get("hsn_code", ""),
                it["qty"],
                it.get("unit", "BOX"),
                it.get("bonus", 0),
                it.get("mrp", 0),
                it.get("rev_mrp") if it.get("rev_mrp") not in ("", None) else None,
                it.get("expiry_date", ""),
                it["rate"],
                it["line_total"],
                it["sgst_rate"],
                it["sgst_amount"],
                it["cgst_rate"],
                it["cgst_amount"],
                it["total_amount"],
            ),
        )


def _apply_invoice_stock_delta(
    conn: sqlite3.Connection,
    items: List[Dict[str, Any]],
    invoice_number: str,
    reverse: bool = False,
    enforce_sufficient: bool = False,
) -> None:
    """Deduct (or restore if reverse=True) qty + bonus from each item's batch stock."""
    for it in items:
        batch_id = it.get("batch_id")
        if not batch_id:
            continue
        brow = conn.execute(
            """
            SELECT mb.*, m.name AS medicine_name
            FROM medicine_batches mb
            JOIN medicines m ON m.id = mb.medicine_id
            WHERE mb.id = ?
            """,
            (int(batch_id),),
        ).fetchone()
        if brow is None:
            continue

        total_out = float(it.get("qty") or 0) + float(it.get("bonus") or 0)
        if total_out == 0:
            continue

        delta = total_out if reverse else -total_out
        current_stock = float(brow["stock_qty"] or 0)
        new_stock = round(current_stock + delta, 3)

        if not reverse and enforce_sufficient and new_stock < 0:
            raise ValueError(
                f"Insufficient stock for {brow['medicine_name']} (Batch {brow['batch_no']}): "
                f"available {current_stock:g}, required {total_out:g} (Qty {it.get('qty') or 0:g} + Bonus {it.get('bonus') or 0:g})."
            )

        conn.execute("UPDATE medicine_batches SET stock_qty = ? WHERE id = ?", (new_stock, int(batch_id)))
        _record_stock_movement(
            conn,
            int(batch_id),
            brow["medicine_id"],
            brow["medicine_name"],
            brow["batch_no"],
            delta,
            new_stock,
            "SALE_REVERSAL" if reverse else "SALE",
            f"Invoice #{invoice_number}",
            f"Qty {it.get('qty') or 0:g} + Bonus {it.get('bonus') or 0:g}",
        )


def _row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


# --- Authentication, Users & Sessions ---

_PBKDF2_ITERS = 200_000


def hash_password(password: str) -> str:
    """Hash a password with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters long.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS)
    return f"pbkdf2_sha256${_PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        scheme, iters_s, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def _sanitize_user(row: sqlite3.Row | Dict[str, Any]) -> Dict[str, Any]:
    d = dict(row)
    d.pop("password_hash", None)
    d["is_active"] = bool(d.get("is_active", 1))
    d["must_change_password"] = bool(d.get("must_change_password", 0))
    return d


def has_default_admin_password(db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT must_change_password FROM users WHERE username = 'admin' COLLATE NOCASE"
        ).fetchone()
        return bool(row and row["must_change_password"])


def authenticate_user(username: str, password: str, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    uname = (username or "").strip()
    if not uname or not password:
        return None
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (uname,)).fetchone()
        if row is None or not row["is_active"]:
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return _sanitize_user(row)


def create_session(user_id: int, ttl_days: int = 7, db_path: str = DEFAULT_DB_PATH) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(days=ttl_days)).isoformat()
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, int(user_id), expires),
        )
    return token


def get_session_user(token: Optional[str], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    now_iso = datetime.now(timezone.utc).isoformat()
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT u.*, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= now_iso or not row["is_active"]:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return _sanitize_user(row)


def delete_session(token: Optional[str], db_path: str = DEFAULT_DB_PATH) -> None:
    if not token:
        return
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def list_users(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT id, username, full_name, role, is_active, must_change_password, created_at FROM users ORDER BY id ASC"
        ).fetchall()
        return [_sanitize_user(r) for r in rows]


def create_user(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    username = str(data.get("username") or "").strip()
    if not username or len(username) < 2:
        raise ValueError("Username must be at least 2 characters.")
    password = str(data.get("password") or "")
    pw_hash = hash_password(password)
    role = str(data.get("role") or "staff").strip().lower()
    if role not in ("admin", "staff"):
        role = "staff"
    full_name = str(data.get("full_name") or "").strip() or username
    is_active = 1 if data.get("is_active", True) else 0
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO users (username, full_name, role, password_hash, is_active, must_change_password)
            VALUES (?, ?, ?, ?, ?, 0)
            """,
            (username, full_name, role, pw_hash, is_active),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _sanitize_user(row)


def update_user(
    user_id: int, data: Dict[str, Any], acting_user_id: int, db_path: str = DEFAULT_DB_PATH
) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if existing is None:
            return None

        full_name = str(data.get("full_name") if data.get("full_name") is not None else existing["full_name"]).strip()
        role = str(data.get("role") or existing["role"]).strip().lower()
        if role not in ("admin", "staff"):
            role = existing["role"]
        is_active = 1 if data.get("is_active", bool(existing["is_active"])) else 0

        if user_id == acting_user_id and not is_active:
            raise ValueError("You cannot deactivate your own account while signed in.")
        if user_id == acting_user_id and role != "admin":
            raise ValueError("You cannot remove your own admin role.")

        new_pw = data.get("password")
        if new_pw:
            pw_hash = hash_password(str(new_pw))
            conn.execute(
                "UPDATE users SET full_name = ?, role = ?, is_active = ?, password_hash = ?, must_change_password = 0 WHERE id = ?",
                (full_name, role, is_active, pw_hash, user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET full_name = ?, role = ?, is_active = ? WHERE id = ?",
                (full_name, role, is_active, user_id),
            )
        if not is_active:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _sanitize_user(row)


def delete_user(user_id: int, acting_user_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    if user_id == acting_user_id:
        raise ValueError("You cannot delete your own active account.")
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return cur.rowcount > 0


def change_password(user_id: int, current_password: str, new_password: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise ValueError("User not found.")
        if not verify_password(current_password, row["password_hash"]):
            raise ValueError("Current password is incorrect.")
        new_hash = hash_password(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (new_hash, user_id),
        )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _sanitize_user(updated)


# --- Settings ---

def get_settings(db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
        d = dict(row)
        d["allow_negative_stock"] = bool(d.get("allow_negative_stock", 1))
        return d


def update_settings(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE settings SET
                company_name = ?,
                company_subtitle = ?,
                address_line1 = ?,
                address_line2 = ?,
                phone = ?,
                dl_no = ?,
                gstin = ?,
                signatory_for = ?,
                signatory_label = ?,
                next_invoice_number = ?,
                allow_negative_stock = ?
            WHERE id = 1
            """,
            (
                data["company_name"].strip(),
                data.get("company_subtitle", "").strip(),
                data.get("address_line1", "").strip(),
                data.get("address_line2", "").strip(),
                data.get("phone", "").strip(),
                data.get("dl_no", "").strip(),
                data.get("gstin", "").strip(),
                data.get("signatory_for", "").strip(),
                data.get("signatory_label", "Authorized Signatory").strip(),
                int(data.get("next_invoice_number", 524)),
                1 if data.get("allow_negative_stock", True) else 0,
            ),
        )
    return get_settings(db_path)


# --- Customers ---

def list_customers(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM customers ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]


def get_customer(customer_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        return _row_to_dict(conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone())


def create_customer(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO customers (name, address_line1, address_line2, phone, dl_no, gstin)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"].strip(),
                data.get("address_line1", "").strip(),
                data.get("address_line2", "").strip(),
                data.get("phone", "").strip(),
                data.get("dl_no", "").strip(),
                data.get("gstin", "").strip(),
            ),
        )
        cid = cur.lastrowid
    return get_customer(cid, db_path)  # type: ignore[return-value]


def update_customer(customer_id: int, data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE customers SET
                name = ?, address_line1 = ?, address_line2 = ?, phone = ?, dl_no = ?, gstin = ?
            WHERE id = ?
            """,
            (
                data["name"].strip(),
                data.get("address_line1", "").strip(),
                data.get("address_line2", "").strip(),
                data.get("phone", "").strip(),
                data.get("dl_no", "").strip(),
                data.get("gstin", "").strip(),
                customer_id,
            ),
        )
        if cur.rowcount == 0:
            return None
    return get_customer(customer_id, db_path)


def delete_customer(customer_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
        return cur.rowcount > 0


# --- Medicines & Batches ---

def list_medicines(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        meds = [
            dict(r)
            for r in conn.execute("SELECT * FROM medicines ORDER BY name COLLATE NOCASE").fetchall()
        ]
        batches = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM medicine_batches ORDER BY medicine_id, id DESC"
            ).fetchall()
        ]
    by_med: Dict[int, List[Dict[str, Any]]] = {}
    for b in batches:
        by_med.setdefault(b["medicine_id"], []).append(b)
    for m in meds:
        m["batches"] = by_med.get(m["id"], [])
        m["total_stock"] = round(sum(float(b.get("stock_qty") or 0) for b in m["batches"]), 3)
    return meds


def get_medicine(medicine_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM medicines WHERE id = ?", (medicine_id,)).fetchone()
        if row is None:
            return None
        med = dict(row)
        med["batches"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM medicine_batches WHERE medicine_id = ? ORDER BY id DESC",
                (medicine_id,),
            ).fetchall()
        ]
        med["total_stock"] = round(sum(float(b.get("stock_qty") or 0) for b in med["batches"]), 3)
        return med


def create_medicine(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    mfg_name = data.get("manufacturer_name", "").strip()
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO medicines (name, hsn_code, unit, default_sgst, default_cgst, default_rate, manufacturer_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"].strip(),
                data.get("hsn_code", "").strip(),
                (data.get("unit") or "BOX").strip(),
                float(data.get("default_sgst", 2.5)),
                float(data.get("default_cgst", 2.5)),
                float(data.get("default_rate") or 0),
                mfg_name,
            ),
        )
        med_id = cur.lastrowid
        if data.get("batch_no"):
            rev_mrp = data.get("rev_mrp")
            stock_qty = float(data.get("stock_qty") or 0)
            low_thresh = float(data.get("low_stock_threshold") if data.get("low_stock_threshold") not in (None, "") else 10)
            bcur = conn.execute(
                """
                INSERT INTO medicine_batches (
                    medicine_id, batch_no, mrp, rev_mrp, expiry_date, default_rate,
                    stock_qty, low_stock_threshold, manufacturer_name
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    med_id,
                    data["batch_no"].strip(),
                    float(data.get("mrp") or 0),
                    float(rev_mrp) if rev_mrp not in (None, "") else None,
                    data.get("expiry_date", "").strip(),
                    float(data.get("default_rate")) if data.get("default_rate") not in (None, "") else None,
                    stock_qty,
                    low_thresh,
                    mfg_name,
                ),
            )
            if stock_qty != 0:
                _record_stock_movement(
                    conn,
                    bcur.lastrowid,
                    med_id,
                    data["name"].strip(),
                    data["batch_no"].strip(),
                    stock_qty,
                    stock_qty,
                    "PURCHASE" if mfg_name else "OPENING",
                    mfg_name or "Initial Stock",
                    "Added with medicine",
                )
    return get_medicine(med_id, db_path)  # type: ignore[return-value]


def update_medicine(medicine_id: int, data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE medicines SET
                name = ?, hsn_code = ?, unit = ?, default_sgst = ?, default_cgst = ?, default_rate = ?, manufacturer_name = ?
            WHERE id = ?
            """,
            (
                data["name"].strip(),
                data.get("hsn_code", "").strip(),
                (data.get("unit") or "BOX").strip(),
                float(data.get("default_sgst", 2.5)),
                float(data.get("default_cgst", 2.5)),
                float(data.get("default_rate") or 0),
                data.get("manufacturer_name", "").strip(),
                medicine_id,
            ),
        )
        if cur.rowcount == 0:
            return None
    return get_medicine(medicine_id, db_path)


def delete_medicine(medicine_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM medicines WHERE id = ?", (medicine_id,))
        return cur.rowcount > 0


def create_batch(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    rev_mrp = data.get("rev_mrp")
    def_rate = data.get("default_rate")
    purchase_rate = data.get("purchase_rate")
    stock_qty = float(data.get("stock_qty") or 0)
    low_thresh = float(data.get("low_stock_threshold") if data.get("low_stock_threshold") not in (None, "") else 10)
    med_id = int(data["medicine_id"])
    mfg_id = int(data["manufacturer_id"]) if data.get("manufacturer_id") else None
    mfg_name = str(data.get("manufacturer_name") or "").strip()
    bill_no = str(data.get("supplier_bill_no") or "").strip()
    rec_date = str(data.get("received_date") or "").strip()

    with db_session(db_path) as conn:
        mrow = conn.execute("SELECT name, manufacturer_name FROM medicines WHERE id = ?", (med_id,)).fetchone()
        if mrow is None:
            raise ValueError("Selected medicine does not exist.")
        if mfg_id and not mfg_name:
            mf = conn.execute("SELECT name FROM manufacturers WHERE id = ?", (mfg_id,)).fetchone()
            if mf:
                mfg_name = mf["name"]
        if not mfg_name:
            mfg_name = mrow["manufacturer_name"] or ""

        cur = conn.execute(
            """
            INSERT INTO medicine_batches (
                medicine_id, batch_no, mrp, rev_mrp, expiry_date, default_rate,
                stock_qty, low_stock_threshold, manufacturer_id, manufacturer_name,
                supplier_bill_no, received_date, purchase_rate
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                med_id,
                data["batch_no"].strip(),
                float(data.get("mrp") or 0),
                float(rev_mrp) if rev_mrp not in (None, "") else None,
                data.get("expiry_date", "").strip(),
                float(def_rate) if def_rate not in (None, "") else None,
                stock_qty,
                low_thresh,
                mfg_id,
                mfg_name,
                bill_no,
                rec_date,
                float(purchase_rate) if purchase_rate not in (None, "") else None,
            ),
        )
        bid = cur.lastrowid
        if stock_qty != 0:
            ref = f"{mfg_name} ({bill_no})" if mfg_name and bill_no else (mfg_name or bill_no or "Initial Batch Stock")
            _record_stock_movement(
                conn,
                bid,
                med_id,
                mrow["name"],
                data["batch_no"].strip(),
                stock_qty,
                stock_qty,
                "PURCHASE" if (mfg_name or bill_no) else "OPENING",
                ref,
                "New batch received" if (mfg_name or bill_no) else "Created batch",
            )
        row = conn.execute("SELECT * FROM medicine_batches WHERE id = ?", (bid,)).fetchone()
        return dict(row)


def update_batch(batch_id: int, data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    rev_mrp = data.get("rev_mrp")
    def_rate = data.get("default_rate")
    with db_session(db_path) as conn:
        old = conn.execute(
            """
            SELECT mb.*, m.name AS medicine_name
            FROM medicine_batches mb
            JOIN medicines m ON m.id = mb.medicine_id
            WHERE mb.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if old is None:
            return None

        new_stock = float(data["stock_qty"]) if data.get("stock_qty") not in (None, "") else float(old["stock_qty"])
        low_thresh = (
            float(data["low_stock_threshold"])
            if data.get("low_stock_threshold") not in (None, "")
            else float(old["low_stock_threshold"])
        )

        conn.execute(
            """
            UPDATE medicine_batches SET
                batch_no = ?, mrp = ?, rev_mrp = ?, expiry_date = ?, default_rate = ?,
                stock_qty = ?, low_stock_threshold = ?
            WHERE id = ?
            """,
            (
                data["batch_no"].strip(),
                float(data.get("mrp") or 0),
                float(rev_mrp) if rev_mrp not in (None, "") else None,
                data.get("expiry_date", "").strip(),
                float(def_rate) if def_rate not in (None, "") else None,
                new_stock,
                low_thresh,
                batch_id,
            ),
        )

        diff = round(new_stock - float(old["stock_qty"]), 3)
        if diff != 0:
            _record_stock_movement(
                conn,
                batch_id,
                old["medicine_id"],
                old["medicine_name"],
                data["batch_no"].strip(),
                diff,
                new_stock,
                "ADJUSTMENT",
                "Batch Edit",
                "Stock updated while editing batch",
            )
        row = conn.execute("SELECT * FROM medicine_batches WHERE id = ?", (batch_id,)).fetchone()
        return dict(row)


def delete_batch(batch_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM medicine_batches WHERE id = ?", (batch_id,))
        return cur.rowcount > 0


# --- Manufacturers & Stock-In (New Batch Arrivals) ---

def list_manufacturers(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM manufacturers ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]


def get_manufacturer(mfg_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        return _row_to_dict(conn.execute("SELECT * FROM manufacturers WHERE id = ?", (mfg_id,)).fetchone())


def create_manufacturer(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO manufacturers (name, address, phone, dl_no, gstin)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                data["name"].strip(),
                data.get("address", "").strip(),
                data.get("phone", "").strip(),
                data.get("dl_no", "").strip(),
                data.get("gstin", "").strip(),
            ),
        )
        mid = cur.lastrowid
    return get_manufacturer(mid, db_path)  # type: ignore[return-value]


def update_manufacturer(mfg_id: int, data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE manufacturers SET name = ?, address = ?, phone = ?, dl_no = ?, gstin = ?
            WHERE id = ?
            """,
            (
                data["name"].strip(),
                data.get("address", "").strip(),
                data.get("phone", "").strip(),
                data.get("dl_no", "").strip(),
                data.get("gstin", "").strip(),
                mfg_id,
            ),
        )
        if cur.rowcount == 0:
            return None
    return get_manufacturer(mfg_id, db_path)


def delete_manufacturer(mfg_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM manufacturers WHERE id = ?", (mfg_id,))
        return cur.rowcount > 0


def list_purchase_receipts(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT pr.*, (SELECT COUNT(*) FROM purchase_items pi WHERE pi.receipt_id = pr.id) AS item_count,
                   (SELECT COALESCE(SUM(pi.qty + pi.free_qty), 0) FROM purchase_items pi WHERE pi.receipt_id = pr.id) AS total_units
            FROM purchase_receipts pr
            ORDER BY pr.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_purchase_receipt(receipt_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM purchase_receipts WHERE id = ?", (receipt_id,)).fetchone()
        if row is None:
            return None
        rec = dict(row)
        rec["items"] = [
            dict(r)
            for r in conn.execute("SELECT * FROM purchase_items WHERE receipt_id = ? ORDER BY id ASC", (receipt_id,)).fetchall()
        ]
        return rec


def receive_stock_from_manufacturer(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Receive inward medicine stock (typically as new batches) from a pharmaceutical manufacturer."""
    items = data.get("items") or []
    if not items:
        raise ValueError("Please add at least one medicine batch row to receive stock.")

    bill_number = str(data.get("bill_number") or "").strip() or "STOCK-IN"
    receipt_date = str(data.get("receipt_date") or "").strip()
    if not receipt_date:
        raise ValueError("Receipt / Arrival Date is required.")

    with db_session(db_path) as conn:
        mfg_id = data.get("manufacturer_id")
        mfg_name = str(data.get("manufacturer_name") or "").strip()
        mfg_gstin = str(data.get("manufacturer_gstin") or "").strip()

        if mfg_id:
            mf = conn.execute("SELECT * FROM manufacturers WHERE id = ?", (int(mfg_id),)).fetchone()
            if mf is not None:
                mfg_name = mfg_name or mf["name"]
                mfg_gstin = mfg_gstin or mf["gstin"]
        elif mfg_name:
            existing_mf = conn.execute(
                "SELECT * FROM manufacturers WHERE name = ? COLLATE NOCASE", (mfg_name,)
            ).fetchone()
            if existing_mf is not None:
                mfg_id = existing_mf["id"]
                mfg_gstin = mfg_gstin or existing_mf["gstin"]
            else:
                mf_cur = conn.execute(
                    "INSERT INTO manufacturers (name, gstin) VALUES (?, ?)", (mfg_name, mfg_gstin)
                )
                mfg_id = mf_cur.lastrowid

        if not mfg_name:
            raise ValueError("Pharmaceutical Manufacturing Company name is required.")

        subtotal = 0.0
        total_gst = 0.0
        prepared_items: List[Dict[str, Any]] = []

        for it in items:
            med_id = int(it["medicine_id"])
            mrow = conn.execute("SELECT * FROM medicines WHERE id = ?", (med_id,)).fetchone()
            if mrow is None:
                raise ValueError("Selected medicine does not exist.")

            qty = float(it.get("qty") or 0)
            free_qty = float(it.get("free_qty") or 0)
            total_in = round(qty + free_qty, 3)
            if total_in <= 0:
                raise ValueError(f"Received Qty + Free must be greater than 0 for {mrow['name']}.")

            p_rate = float(it.get("purchase_rate") or 0)
            gst_rate = float(it.get("gst_rate") if it.get("gst_rate") not in (None, "") else (mrow["default_sgst"] + mrow["default_cgst"]))
            lt = round(qty * p_rate, 2)
            ga = round(lt * gst_rate / 100.0, 2)
            ta = round(lt + ga, 2)
            subtotal = round(subtotal + lt, 2)
            total_gst = round(total_gst + ga, 2)

            existing_batch_id = it.get("batch_id")
            if existing_batch_id:
                brow = conn.execute(
                    "SELECT * FROM medicine_batches WHERE id = ? AND medicine_id = ?",
                    (int(existing_batch_id), med_id),
                ).fetchone()
                if brow is None:
                    raise ValueError(f"Selected existing batch not found for {mrow['name']}.")
                batch_id = brow["id"]
                batch_no = brow["batch_no"]
                mrp = float(brow["mrp"])
                rev_mrp = brow["rev_mrp"]
                expiry_date = brow["expiry_date"]
                new_stock = round(float(brow["stock_qty"] or 0) + total_in, 3)
                conn.execute(
                    """
                    UPDATE medicine_batches SET
                        stock_qty = ?,
                        manufacturer_id = COALESCE(manufacturer_id, ?),
                        manufacturer_name = CASE WHEN manufacturer_name = '' THEN ? ELSE manufacturer_name END
                    WHERE id = ?
                    """,
                    (new_stock, int(mfg_id) if mfg_id else None, mfg_name, batch_id),
                )
            else:
                batch_no = str(it.get("batch_no") or "").strip()
                if not batch_no:
                    raise ValueError(f"Batch No is required for new batch of {mrow['name']}.")
                dup = conn.execute(
                    "SELECT id FROM medicine_batches WHERE medicine_id = ? AND batch_no = ?",
                    (med_id, batch_no),
                ).fetchone()
                if dup is not None:
                    raise ValueError(
                        f"Batch '{batch_no}' already exists for {mrow['name']}. "
                        "Choose 'Existing Batch' to add stock to it, or enter a new Batch No."
                    )
                mrp = float(it.get("mrp") or 0)
                rev_mrp_val = it.get("rev_mrp")
                rev_mrp = float(rev_mrp_val) if rev_mrp_val not in (None, "") else None
                sale_rate_val = it.get("default_rate")
                if sale_rate_val in (None, ""):
                    sale_rate_val = it.get("sale_rate")
                if sale_rate_val not in (None, ""):
                    batch_sale_rate = float(sale_rate_val)
                elif mrow["default_rate"] not in (None, ""):
                    batch_sale_rate = float(mrow["default_rate"])
                else:
                    batch_sale_rate = None
                expiry_date = str(it.get("expiry_date") or "").strip()
                low_thresh = float(it.get("low_stock_threshold") if it.get("low_stock_threshold") not in (None, "") else 10)
                new_stock = total_in
                bcur = conn.execute(
                    """
                    INSERT INTO medicine_batches (
                        medicine_id, batch_no, mrp, rev_mrp, expiry_date, default_rate,
                        stock_qty, low_stock_threshold, manufacturer_id, manufacturer_name,
                        supplier_bill_no, received_date, purchase_rate
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        med_id,
                        batch_no,
                        mrp,
                        rev_mrp,
                        expiry_date,
                        batch_sale_rate,
                        new_stock,
                        low_thresh,
                        int(mfg_id) if mfg_id else None,
                        mfg_name,
                        bill_number,
                        receipt_date,
                        p_rate if p_rate > 0 else None,
                    ),
                )
                batch_id = bcur.lastrowid

            _record_stock_movement(
                conn,
                batch_id,
                med_id,
                mrow["name"],
                batch_no,
                total_in,
                new_stock,
                "PURCHASE",
                f"{mfg_name} ({bill_number})",
                f"New batch stock in: Qty {qty:g} + Free {free_qty:g}" if not existing_batch_id else f"Restock: Qty {qty:g} + Free {free_qty:g}",
            )

            prepared_items.append(
                {
                    "medicine_id": med_id,
                    "batch_id": batch_id,
                    "particular": mrow["name"],
                    "batch_no": batch_no,
                    "mrp": mrp,
                    "rev_mrp": rev_mrp,
                    "expiry_date": expiry_date,
                    "qty": qty,
                    "free_qty": free_qty,
                    "unit": mrow["unit"] or "BOX",
                    "purchase_rate": p_rate,
                    "gst_rate": gst_rate,
                    "line_total": lt,
                    "gst_amount": ga,
                    "total_amount": ta,
                }
            )

        total_amount = round(subtotal + total_gst, 2)
        rcur = conn.execute(
            """
            INSERT INTO purchase_receipts (
                bill_number, receipt_date, manufacturer_id, manufacturer_name, manufacturer_gstin,
                subtotal, total_gst, total_amount, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bill_number,
                receipt_date,
                int(mfg_id) if mfg_id else None,
                mfg_name,
                mfg_gstin,
                subtotal,
                total_gst,
                total_amount,
                str(data.get("notes") or "").strip(),
            ),
        )
        receipt_id = rcur.lastrowid

        for pi in prepared_items:
            conn.execute(
                """
                INSERT INTO purchase_items (
                    receipt_id, medicine_id, batch_id, particular, batch_no,
                    mrp, rev_mrp, expiry_date, qty, free_qty, unit,
                    purchase_rate, gst_rate, line_total, gst_amount, total_amount
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    pi["medicine_id"],
                    pi["batch_id"],
                    pi["particular"],
                    pi["batch_no"],
                    pi["mrp"],
                    pi["rev_mrp"],
                    pi["expiry_date"],
                    pi["qty"],
                    pi["free_qty"],
                    pi["unit"],
                    pi["purchase_rate"],
                    pi["gst_rate"],
                    pi["line_total"],
                    pi["gst_amount"],
                    pi["total_amount"],
                ),
            )

    return get_purchase_receipt(receipt_id, db_path)  # type: ignore[return-value]


def delete_purchase_receipt(receipt_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    """Delete a purchase receipt and reverse the stock it added."""
    with db_session(db_path) as conn:
        rec = conn.execute("SELECT * FROM purchase_receipts WHERE id = ?", (receipt_id,)).fetchone()
        if rec is None:
            return False
        items = [
            dict(r)
            for r in conn.execute("SELECT * FROM purchase_items WHERE receipt_id = ?", (receipt_id,)).fetchall()
        ]
        for it in items:
            if not it.get("batch_id"):
                continue
            brow = conn.execute("SELECT * FROM medicine_batches WHERE id = ?", (it["batch_id"],)).fetchone()
            if brow is None:
                continue
            total_in = float(it.get("qty") or 0) + float(it.get("free_qty") or 0)
            new_stock = round(float(brow["stock_qty"] or 0) - total_in, 3)
            conn.execute("UPDATE medicine_batches SET stock_qty = ? WHERE id = ?", (new_stock, brow["id"]))
            _record_stock_movement(
                conn,
                brow["id"],
                it["medicine_id"],
                it["particular"],
                it["batch_no"],
                -total_in,
                new_stock,
                "PURCHASE_REVERSAL",
                f"{rec['manufacturer_name']} ({rec['bill_number']})",
                "Purchase receipt deleted",
            )
        conn.execute("DELETE FROM purchase_receipts WHERE id = ?", (receipt_id,))
        return True


# --- Stock Management ---

def list_stock_inventory(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    """Return every medicine batch joined with medicine and manufacturer info for inventory view."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                mb.id AS batch_id,
                mb.medicine_id,
                m.name AS particular,
                m.hsn_code,
                m.unit,
                m.default_sgst,
                m.default_cgst,
                mb.batch_no,
                mb.mrp,
                mb.rev_mrp,
                mb.expiry_date,
                mb.default_rate,
                mb.stock_qty,
                mb.low_stock_threshold,
                COALESCE(NULLIF(mb.manufacturer_name, ''), m.manufacturer_name, '') AS manufacturer_name,
                mb.supplier_bill_no,
                mb.received_date,
                mb.purchase_rate
            FROM medicine_batches mb
            JOIN medicines m ON m.id = mb.medicine_id
            ORDER BY m.name COLLATE NOCASE ASC, mb.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def adjust_batch_stock(
    batch_id: int,
    change_qty: float,
    movement_type: str = "PURCHASE",
    reference: str = "",
    notes: str = "",
    db_path: str = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Add or deduct stock for a batch and record a movement entry."""
    delta = float(change_qty)
    if delta == 0:
        raise ValueError("Stock quantity change cannot be zero.")

    allowed_types = {"PURCHASE", "OPENING", "ADJUSTMENT", "RETURN"}
    mtype = movement_type.upper().strip() if movement_type else "ADJUSTMENT"
    if mtype not in allowed_types:
        mtype = "ADJUSTMENT"

    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT mb.*, m.name AS medicine_name
            FROM medicine_batches mb
            JOIN medicines m ON m.id = mb.medicine_id
            WHERE mb.id = ?
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Batch not found.")

        new_balance = round(float(row["stock_qty"] or 0) + delta, 3)
        conn.execute("UPDATE medicine_batches SET stock_qty = ? WHERE id = ?", (new_balance, batch_id))
        _record_stock_movement(
            conn,
            batch_id,
            row["medicine_id"],
            row["medicine_name"],
            row["batch_no"],
            delta,
            new_balance,
            mtype,
            reference.strip(),
            notes.strip(),
        )
        updated = conn.execute("SELECT * FROM medicine_batches WHERE id = ?", (batch_id,)).fetchone()
        res = dict(updated)
        res["particular"] = row["medicine_name"]
        return res


def list_stock_movements(
    batch_id: Optional[int] = None,
    limit: int = 200,
    db_path: str = DEFAULT_DB_PATH,
) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        if batch_id is not None:
            rows = conn.execute(
                "SELECT * FROM stock_movements WHERE batch_id = ? ORDER BY id DESC LIMIT ?",
                (int(batch_id), int(limit)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM stock_movements ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]


# --- Invoices ---

def list_invoices(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT i.*, (SELECT COUNT(*) FROM invoice_items ii WHERE ii.invoice_id = i.id) AS item_count
            FROM invoices i
            ORDER BY i.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_invoice(invoice_id: int, db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if row is None:
            return None
        inv = dict(row)
        inv["items"] = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY line_order ASC",
                (invoice_id,),
            ).fetchall()
        ]
        return inv


def create_invoice(data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    items = data.get("items") or []
    if not items:
        raise ValueError("Invoice must contain at least one medicine line item.")

    calc = calculate_invoice(items)
    with db_session(db_path) as conn:
        srow = conn.execute("SELECT next_invoice_number, allow_negative_stock FROM settings WHERE id = 1").fetchone()
        enforce_stock = not bool(srow["allow_negative_stock"]) if srow is not None else False

        customer_id = data.get("customer_id")
        customer_snap = {
            "name": data.get("customer_name", "").strip(),
            "address1": data.get("customer_address1", "").strip(),
            "address2": data.get("customer_address2", "").strip(),
            "phone": data.get("customer_phone", "").strip(),
            "dl_no": data.get("customer_dl_no", "").strip(),
            "gstin": data.get("customer_gstin", "").strip(),
        }
        if customer_id:
            crow = conn.execute("SELECT * FROM customers WHERE id = ?", (int(customer_id),)).fetchone()
            if crow is not None:
                customer_snap = {
                    "name": customer_snap["name"] or crow["name"],
                    "address1": customer_snap["address1"] or crow["address_line1"],
                    "address2": customer_snap["address2"] or crow["address_line2"],
                    "phone": customer_snap["phone"] or crow["phone"],
                    "dl_no": customer_snap["dl_no"] or crow["dl_no"],
                    "gstin": customer_snap["gstin"] or crow["gstin"],
                }

        if not customer_snap["name"]:
            raise ValueError("Customer / Distributor name is required.")

        inv_number = str(data.get("invoice_number", "")).strip()
        if not inv_number:
            inv_number = str(srow["next_invoice_number"])

        cur = conn.execute(
            """
            INSERT INTO invoices (
                invoice_number, invoice_date, customer_id, customer_name,
                customer_address1, customer_address2, customer_phone, customer_dl_no, customer_gstin,
                subtotal, total_cgst, total_sgst, total_value, amount_in_words, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inv_number,
                data["invoice_date"].strip(),
                int(customer_id) if customer_id else None,
                customer_snap["name"],
                customer_snap["address1"],
                customer_snap["address2"],
                customer_snap["phone"],
                customer_snap["dl_no"],
                customer_snap["gstin"],
                calc["subtotal"],
                calc["total_cgst"],
                calc["total_sgst"],
                calc["total_value"],
                calc["amount_in_words"],
                data.get("notes", "").strip(),
            ),
        )
        invoice_id = cur.lastrowid
        _insert_invoice_items(conn, invoice_id, calc["items"])
        _apply_invoice_stock_delta(conn, calc["items"], inv_number, reverse=False, enforce_sufficient=enforce_stock)

        if inv_number.isdigit():
            num_val = int(inv_number)
            conn.execute(
                """
                UPDATE settings
                SET next_invoice_number = CASE
                    WHEN next_invoice_number <= ? THEN ?
                    ELSE next_invoice_number
                END
                WHERE id = 1
                """,
                (num_val, num_val + 1),
            )
    return get_invoice(invoice_id, db_path)  # type: ignore[return-value]


def update_invoice(invoice_id: int, data: Dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    items = data.get("items") or []
    if not items:
        raise ValueError("Invoice must contain at least one medicine line item.")

    calc = calculate_invoice(items)
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT id, invoice_number FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if existing is None:
            return None

        srow = conn.execute("SELECT allow_negative_stock FROM settings WHERE id = 1").fetchone()
        enforce_stock = not bool(srow["allow_negative_stock"]) if srow is not None else False

        old_items = [
            dict(r)
            for r in conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,)).fetchall()
        ]
        _apply_invoice_stock_delta(conn, old_items, existing["invoice_number"], reverse=True)

        customer_id = data.get("customer_id")
        customer_snap = {
            "name": data.get("customer_name", "").strip(),
            "address1": data.get("customer_address1", "").strip(),
            "address2": data.get("customer_address2", "").strip(),
            "phone": data.get("customer_phone", "").strip(),
            "dl_no": data.get("customer_dl_no", "").strip(),
            "gstin": data.get("customer_gstin", "").strip(),
        }
        if customer_id:
            crow = conn.execute("SELECT * FROM customers WHERE id = ?", (int(customer_id),)).fetchone()
            if crow is not None:
                customer_snap = {
                    "name": customer_snap["name"] or crow["name"],
                    "address1": customer_snap["address1"] or crow["address_line1"],
                    "address2": customer_snap["address2"] or crow["address_line2"],
                    "phone": customer_snap["phone"] or crow["phone"],
                    "dl_no": customer_snap["dl_no"] or crow["dl_no"],
                    "gstin": customer_snap["gstin"] or crow["gstin"],
                }

        new_inv_number = str(data["invoice_number"]).strip()
        conn.execute(
            """
            UPDATE invoices SET
                invoice_number = ?,
                invoice_date = ?,
                customer_id = ?,
                customer_name = ?,
                customer_address1 = ?,
                customer_address2 = ?,
                customer_phone = ?,
                customer_dl_no = ?,
                customer_gstin = ?,
                subtotal = ?,
                total_cgst = ?,
                total_sgst = ?,
                total_value = ?,
                amount_in_words = ?,
                notes = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                new_inv_number,
                data["invoice_date"].strip(),
                int(customer_id) if customer_id else None,
                customer_snap["name"],
                customer_snap["address1"],
                customer_snap["address2"],
                customer_snap["phone"],
                customer_snap["dl_no"],
                customer_snap["gstin"],
                calc["subtotal"],
                calc["total_cgst"],
                calc["total_sgst"],
                calc["total_value"],
                calc["amount_in_words"],
                data.get("notes", "").strip(),
                invoice_id,
            ),
        )
        conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
        _insert_invoice_items(conn, invoice_id, calc["items"])
        _apply_invoice_stock_delta(conn, calc["items"], new_inv_number, reverse=False, enforce_sufficient=enforce_stock)
    return get_invoice(invoice_id, db_path)


def delete_invoice(invoice_id: int, db_path: str = DEFAULT_DB_PATH) -> bool:
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT id, invoice_number FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if existing is None:
            return False
        old_items = [
            dict(r)
            for r in conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,)).fetchall()
        ]
        _apply_invoice_stock_delta(conn, old_items, existing["invoice_number"], reverse=True)
        cur = conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
        return cur.rowcount > 0


def get_customer_last_rates(customer_id: int, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Dict[str, Any]]:
    """Return latest rate, qty, and bonus per medicine_id (and particular name) for a customer."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT ii.medicine_id, ii.particular, ii.rate, ii.qty, ii.bonus, ii.sgst_rate, ii.cgst_rate, i.invoice_number, i.invoice_date
            FROM invoice_items ii
            JOIN invoices i ON i.id = ii.invoice_id
            WHERE i.customer_id = ?
            ORDER BY i.id DESC, ii.id DESC
            """,
            (customer_id,),
        ).fetchall()
    result: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        key = str(r["medicine_id"]) if r["medicine_id"] is not None else r["particular"]
        if key not in result:
            result[key] = dict(r)
    return result


# --- Backup & Restore ---

_SAFE_BACKUP_RE = re.compile(r"^[A-Za-z0-9_.-]+\.db$")
_REQUIRED_TABLES = {"settings", "customers", "medicines", "medicine_batches", "invoices", "users"}


def get_backup_dir(db_path: str = DEFAULT_DB_PATH) -> str:
    bdir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    os.makedirs(bdir, exist_ok=True)
    return bdir


def _validate_backup_filename(filename: str) -> str:
    clean = os.path.basename((filename or "").strip())
    if not clean or not _SAFE_BACKUP_RE.fullmatch(clean):
        raise ValueError("Invalid backup filename.")
    return clean


def create_backup(label: str = "", db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Create a consistent SQLite online backup snapshot in data/backups/."""
    if not os.path.exists(db_path):
        init_db(db_path)

    bdir = get_backup_dir(db_path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_lbl = re.sub(r"[^A-Za-z0-9_-]+", "_", (label or "").strip()).strip("_")
    suffix = f"_{safe_lbl}" if safe_lbl else ""
    filename = f"liveon_backup_{stamp}{suffix}.db"
    target_path = os.path.join(bdir, filename)
    idx = 1
    while os.path.exists(target_path):
        filename = f"liveon_backup_{stamp}_{idx}{suffix}.db"
        target_path = os.path.join(bdir, filename)
        idx += 1

    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    st = os.stat(target_path)
    return {
        "filename": filename,
        "size_bytes": st.st_size,
        "created_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }


def ensure_daily_auto_backup(db_path: str = DEFAULT_DB_PATH, keep_auto: int = 30) -> Optional[Dict[str, Any]]:
    """Create one automatic backup per day if none exists yet for today."""
    if not os.path.exists(db_path):
        return None
    bdir = get_backup_dir(db_path)
    today_prefix = f"liveon_backup_{datetime.now().strftime('%Y%m%d')}_"
    existing = os.listdir(bdir)
    if any(fn.startswith(today_prefix) and fn.endswith("_auto.db") for fn in existing):
        return None

    created = create_backup(label="auto", db_path=db_path)
    autos = sorted(
        (fn for fn in os.listdir(bdir) if fn.endswith("_auto.db")),
        reverse=True,
    )
    for old_fn in autos[keep_auto:]:
        try:
            os.remove(os.path.join(bdir, old_fn))
        except OSError:
            pass
    return created


def list_backups(db_path: str = DEFAULT_DB_PATH) -> List[Dict[str, Any]]:
    bdir = get_backup_dir(db_path)
    items: List[Dict[str, Any]] = []
    for fn in os.listdir(bdir):
        if not _SAFE_BACKUP_RE.fullmatch(fn):
            continue
        full = os.path.join(bdir, fn)
        if not os.path.isfile(full):
            continue
        st = os.stat(full)
        items.append(
            {
                "filename": fn,
                "size_bytes": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "mtime": st.st_mtime,
            }
        )
    items.sort(key=lambda x: x["mtime"], reverse=True)
    for it in items:
        it.pop("mtime", None)
    return items


def get_backup_bytes(filename: str, db_path: str = DEFAULT_DB_PATH) -> bytes:
    clean = _validate_backup_filename(filename)
    full = os.path.join(get_backup_dir(db_path), clean)
    if not os.path.isfile(full):
        raise FileNotFoundError("Backup file not found.")
    with open(full, "rb") as f:
        return f.read()


def get_live_backup_bytes(db_path: str = DEFAULT_DB_PATH) -> bytes:
    """Create a consistent temporary SQLite snapshot and return its raw bytes."""
    if not os.path.exists(db_path):
        init_db(db_path)
    fd, tmp_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(tmp_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with open(tmp_path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def restore_backup_from_bytes(
    raw_bytes: bytes, db_path: str = DEFAULT_DB_PATH, pre_backup: bool = True
) -> Dict[str, Any]:
    """Validate an uploaded SQLite backup and safely restore it into db_path."""
    if not raw_bytes or not raw_bytes.startswith(b"SQLite format 3\x00"):
        raise ValueError("Invalid file: not a valid SQLite database backup.")

    fd, tmp_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        with open(tmp_path, "wb") as f:
            f.write(raw_bytes)

        check_conn = sqlite3.connect(tmp_path)
        try:
            integrity = check_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0].lower() != "ok":
                raise ValueError("Backup file failed SQLite integrity check.")
            tables = {
                r[0]
                for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            missing = _REQUIRED_TABLES - tables
            if missing:
                raise ValueError(f"Backup file is missing required tables: {', '.join(sorted(missing))}")
        finally:
            check_conn.close()

        safety_backup = None
        if pre_backup and os.path.exists(db_path):
            safety_backup = create_backup(label="pre_restore", db_path=db_path)

        src = sqlite3.connect(tmp_path)
        dst = sqlite3.connect(db_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        init_db(db_path, seed_sample=False)
        return {
            "restored": True,
            "safety_backup": safety_backup["filename"] if safety_backup else None,
        }
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def restore_backup_by_filename(filename: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    raw = get_backup_bytes(filename, db_path=db_path)
    return restore_backup_from_bytes(raw, db_path=db_path, pre_backup=True)


def delete_backup(filename: str, db_path: str = DEFAULT_DB_PATH) -> bool:
    clean = _validate_backup_filename(filename)
    full = os.path.join(get_backup_dir(db_path), clean)
    if not os.path.isfile(full):
        return False
    os.remove(full)
    return True
