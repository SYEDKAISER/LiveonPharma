"""Local HTTP server and JSON REST API for Liveon Pharma Billing."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import sqlite3
from datetime import datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import db
import reports
from calculator import calculate_invoice
from pdf_generator import generate_invoice_pdf_bytes

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


class AppRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving the SPA frontend and JSON/PDF API."""

    db_path: str = db.DEFAULT_DB_PATH

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep console output concise and clean
        pass

    def _send_json(
        self, payload: Any, status: int = HTTPStatus.OK, cookies: Optional[List[str]] = None
    ) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for c in cookies or []:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(body)

    def _get_session_token(self) -> Optional[str]:
        auth_hdr = self.headers.get("Authorization", "")
        if auth_hdr.startswith("Bearer "):
            return auth_hdr[7:].strip()
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            c = SimpleCookie()
            try:
                c.load(cookie_hdr)
                if "lp_session" in c:
                    return c["lp_session"].value
            except Exception:
                return None
        return None

    def _current_user(self) -> Optional[Dict[str, Any]]:
        return db.get_session_user(self._get_session_token(), self.db_path)

    def _require_auth(self, require_admin: bool = False) -> Optional[Dict[str, Any]]:
        user = self._current_user()
        if user is None:
            self._send_error_json("Authentication required.", HTTPStatus.UNAUTHORIZED)
            return None
        if require_admin and user.get("role") != "admin":
            self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
            return None
        return user

    def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST) -> None:
        self._send_json({"error": message}, status=status)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def _send_pdf(self, pdf_bytes: bytes, filename: str, download: bool = False) -> None:
        disp = "attachment" if download else "inline"
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", f'{disp}; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(pdf_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pdf_bytes)

    def _send_csv(self, csv_bytes: bytes, filename: str) -> None:
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(csv_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(csv_bytes)

    def _send_binary(self, raw_bytes: bytes, filename: str) -> None:
        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(raw_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw_bytes)

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "/index.html"
        clean = os.path.normpath(rel_path.lstrip("/"))
        if clean.startswith(".."):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        full_path = os.path.join(STATIC_DIR, clean)
        if not os.path.isfile(full_path):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(full_path)
        with open(full_path, "rb") as f:
            content = f.read()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _parse_id(self, pattern: str, path: str) -> Optional[int]:
        m = re.fullmatch(pattern, path)
        return int(m.group(1)) if m else None

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            if path == "/api/health":
                self._send_json({"ok": True})
                return

            if path == "/api/auth/me":
                user = self._current_user()
                if user is None:
                    self._send_json(
                        {
                            "authenticated": False,
                            "has_default_admin": db.has_default_admin_password(self.db_path),
                        }
                    )
                else:
                    self._send_json({"authenticated": True, "user": user})
                return

            user = self._require_auth()
            if user is None:
                return

            if path == "/api/users":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                self._send_json(db.list_users(self.db_path))
                return

            if path == "/api/backups":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                self._send_json({"backups": db.list_backups(self.db_path)})
                return

            if path == "/api/backups/download-live":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                self._send_binary(db.get_live_backup_bytes(self.db_path), f"Liveon_Backup_{stamp}.db")
                return

            if path.startswith("/api/backups/download/"):
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                fname = path.removeprefix("/api/backups/download/")
                try:
                    self._send_binary(db.get_backup_bytes(fname, self.db_path), fname)
                except FileNotFoundError:
                    self._send_error_json("Backup file not found.", HTTPStatus.NOT_FOUND)
                return

            if path == "/api/settings":
                self._send_json(db.get_settings(self.db_path))
                return

            if path == "/api/customers":
                self._send_json(db.list_customers(self.db_path))
                return

            if path == "/api/manufacturers":
                self._send_json(db.list_manufacturers(self.db_path))
                return

            if path == "/api/purchases":
                self._send_json(db.list_purchase_receipts(self.db_path))
                return

            if (pid := self._parse_id(r"/api/purchases/(\d+)", path)) is not None:
                rec = db.get_purchase_receipt(pid, self.db_path)
                if rec is None:
                    self._send_error_json("Purchase receipt not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(rec)
                return

            if (cid := self._parse_id(r"/api/customers/(\d+)/last-rates", path)) is not None:
                self._send_json(db.get_customer_last_rates(cid, self.db_path))
                return

            if path == "/api/medicines":
                self._send_json(db.list_medicines(self.db_path))
                return

            if path == "/api/stock":
                self._send_json(db.list_stock_inventory(self.db_path))
                return

            if path == "/api/stock/movements":
                bid_str = qs.get("batch_id", [""])[0]
                limit_str = qs.get("limit", ["200"])[0]
                bid = int(bid_str) if bid_str.isdigit() else None
                limit = int(limit_str) if limit_str.isdigit() else 200
                self._send_json(db.list_stock_movements(batch_id=bid, limit=limit, db_path=self.db_path))
                return

            if path in ("/api/reports/gst", "/api/reports/gst/csv", "/api/reports/gst/pdf"):
                from_d = qs.get("from", [""])[0] or None
                to_d = qs.get("to", [""])[0] or None
                cid_str = qs.get("customer_id", [""])[0]
                cid = int(cid_str) if cid_str.isdigit() else None
                report = reports.build_gst_report(from_date=from_d, to_date=to_d, customer_id=cid, db_path=self.db_path)

                if path == "/api/reports/gst":
                    self._send_json(report)
                    return
                if path == "/api/reports/gst/csv":
                    section = qs.get("section", ["invoices"])[0]
                    csv_bytes = reports.gst_report_to_csv(report, section=section)
                    self._send_csv(csv_bytes, f"GST_Report_{section}.csv")
                    return
                settings = db.get_settings(self.db_path)
                pdf_bytes = reports.generate_gst_report_pdf_bytes(report, settings)
                download = qs.get("download", ["0"])[0] in ("1", "true", "yes")
                self._send_pdf(pdf_bytes, "GST_Sales_Report.pdf", download=download)
                return

            if path == "/api/invoices":
                self._send_json(db.list_invoices(self.db_path))
                return

            if (iid := self._parse_id(r"/api/invoices/(\d+)", path)) is not None:
                inv = db.get_invoice(iid, self.db_path)
                if inv is None:
                    self._send_error_json("Invoice not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(inv)
                return

            if (iid := self._parse_id(r"/api/invoices/(\d+)/pdf", path)) is not None:
                inv = db.get_invoice(iid, self.db_path)
                if inv is None:
                    self._send_error_json("Invoice not found.", HTTPStatus.NOT_FOUND)
                    return
                settings = db.get_settings(self.db_path)
                pdf_bytes = generate_invoice_pdf_bytes(inv, settings)
                download = qs.get("download", ["0"])[0] in ("1", "true", "yes")
                self._send_pdf(pdf_bytes, f"Invoice_{inv['invoice_number']}.pdf", download=download)
                return

            self._send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            data = self._read_json_body()

            if path == "/api/auth/login":
                uname = str(data.get("username") or "").strip()
                pw = str(data.get("password") or "")
                user = db.authenticate_user(uname, pw, self.db_path)
                if user is None:
                    self._send_error_json("Invalid username or password.", HTTPStatus.UNAUTHORIZED)
                    return
                token = db.create_session(user["id"], db_path=self.db_path)
                is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                sec_attr = "; Secure" if is_https else ""
                cookie = f"lp_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800{sec_attr}"
                self._send_json({"authenticated": True, "user": user}, cookies=[cookie])
                return

            if path == "/api/auth/logout":
                db.delete_session(self._get_session_token(), self.db_path)
                is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                sec_attr = "; Secure" if is_https else ""
                cookie = f"lp_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{sec_attr}"
                self._send_json({"authenticated": False}, cookies=[cookie])
                return

            user = self._require_auth()
            if user is None:
                return

            if path == "/api/auth/change-password":
                updated = db.change_password(
                    user_id=user["id"],
                    current_password=str(data.get("current_password") or ""),
                    new_password=str(data.get("new_password") or ""),
                    db_path=self.db_path,
                )
                self._send_json({"user": updated})
                return

            if path == "/api/users":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                self._send_json(db.create_user(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/backups":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                created = db.create_backup(label=str(data.get("label") or "manual"), db_path=self.db_path)
                self._send_json(created, HTTPStatus.CREATED)
                return

            if path == "/api/backups/restore":
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                if data.get("filename"):
                    res = db.restore_backup_by_filename(str(data["filename"]), db_path=self.db_path)
                elif data.get("content_base64"):
                    raw = base64.b64decode(str(data["content_base64"]))
                    res = db.restore_backup_from_bytes(raw, db_path=self.db_path)
                else:
                    raise ValueError("Provide either a backup filename or backup file data.")
                self._send_json(res)
                return

            if path == "/api/customers":
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Customer / Distributor name is required.")
                    return
                self._send_json(db.create_customer(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/manufacturers":
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Manufacturer / Company name is required.")
                    return
                self._send_json(db.create_manufacturer(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/purchases":
                self._send_json(db.receive_stock_from_manufacturer(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/medicines":
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Medicine particular name is required.")
                    return
                self._send_json(db.create_medicine(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/batches":
                if not data.get("medicine_id") or not str(data.get("batch_no", "")).strip():
                    self._send_error_json("Medicine and Batch No are required.")
                    return
                self._send_json(db.create_batch(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/stock/adjust":
                if not data.get("batch_id"):
                    self._send_error_json("Batch ID is required.")
                    return
                updated = db.adjust_batch_stock(
                    batch_id=int(data["batch_id"]),
                    change_qty=float(data.get("change_qty", 0)),
                    movement_type=str(data.get("movement_type", "PURCHASE")),
                    reference=str(data.get("reference", "")),
                    notes=str(data.get("notes", "")),
                    db_path=self.db_path,
                )
                self._send_json(updated, HTTPStatus.OK)
                return

            if path == "/api/invoices":
                self._send_json(db.create_invoice(data, self.db_path), HTTPStatus.CREATED)
                return

            if path == "/api/invoices/calculate":
                items = data.get("items") or []
                self._send_json(calculate_invoice(items))
                return

            if path == "/api/invoices/preview-pdf":
                settings = db.get_settings(self.db_path)
                pdf_bytes = generate_invoice_pdf_bytes(data, settings)
                inv_no = str(data.get("invoice_number") or "Preview")
                self._send_pdf(pdf_bytes, f"Invoice_{inv_no}.pdf", download=False)
                return

            self._send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
        except sqlite3.IntegrityError as exc:
            msg = str(exc)
            if "medicines.name" in msg:
                self._send_error_json("A medicine with that name already exists.", HTTPStatus.CONFLICT)
            elif "manufacturers.name" in msg:
                self._send_error_json("A manufacturer with that name already exists.", HTTPStatus.CONFLICT)
            elif "users.username" in msg:
                self._send_error_json("A user with that username already exists.", HTTPStatus.CONFLICT)
            elif "medicine_batches.medicine_id" in msg:
                self._send_error_json("This batch number already exists for this medicine.", HTTPStatus.CONFLICT)
            elif "invoices.invoice_number" in msg:
                self._send_error_json("This invoice number already exists.", HTTPStatus.CONFLICT)
            else:
                self._send_error_json(f"Database constraint error: {msg}", HTTPStatus.CONFLICT)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_PUT(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            data = self._read_json_body()

            if path == "/api/settings":
                user = self._require_auth(require_admin=True)
                if user is None:
                    return
                if not str(data.get("company_name", "")).strip():
                    self._send_error_json("Company name is required.")
                    return
                self._send_json(db.update_settings(data, self.db_path))
                return

            user = self._require_auth()
            if user is None:
                return

            if (uid := self._parse_id(r"/api/users/(\d+)", path)) is not None:
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                updated = db.update_user(uid, data, acting_user_id=user["id"], db_path=self.db_path)
                if updated is None:
                    self._send_error_json("User not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            if (cid := self._parse_id(r"/api/customers/(\d+)", path)) is not None:
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Customer / Distributor name is required.")
                    return
                updated = db.update_customer(cid, data, self.db_path)
                if updated is None:
                    self._send_error_json("Customer not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            if (mfid := self._parse_id(r"/api/manufacturers/(\d+)", path)) is not None:
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Manufacturer / Company name is required.")
                    return
                updated = db.update_manufacturer(mfid, data, self.db_path)
                if updated is None:
                    self._send_error_json("Manufacturer not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            if (mid := self._parse_id(r"/api/medicines/(\d+)", path)) is not None:
                if not str(data.get("name", "")).strip():
                    self._send_error_json("Medicine particular name is required.")
                    return
                updated = db.update_medicine(mid, data, self.db_path)
                if updated is None:
                    self._send_error_json("Medicine not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            if (bid := self._parse_id(r"/api/batches/(\d+)", path)) is not None:
                if not str(data.get("batch_no", "")).strip():
                    self._send_error_json("Batch No is required.")
                    return
                updated = db.update_batch(bid, data, self.db_path)
                if updated is None:
                    self._send_error_json("Batch not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            if (iid := self._parse_id(r"/api/invoices/(\d+)", path)) is not None:
                updated = db.update_invoice(iid, data, self.db_path)
                if updated is None:
                    self._send_error_json("Invoice not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return

            self._send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
        except sqlite3.IntegrityError as exc:
            self._send_error_json(f"Duplicate or conflicting entry: {exc}", HTTPStatus.CONFLICT)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            user = self._require_auth()
            if user is None:
                return

            if (uid := self._parse_id(r"/api/users/(\d+)", path)) is not None:
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                if not db.delete_user(uid, acting_user_id=user["id"], db_path=self.db_path):
                    self._send_error_json("User not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if path.startswith("/api/backups/"):
                if user.get("role") != "admin":
                    self._send_error_json("Administrator permission required.", HTTPStatus.FORBIDDEN)
                    return
                fname = path.removeprefix("/api/backups/")
                if not db.delete_backup(fname, db_path=self.db_path):
                    self._send_error_json("Backup file not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (cid := self._parse_id(r"/api/customers/(\d+)", path)) is not None:
                if not db.delete_customer(cid, self.db_path):
                    self._send_error_json("Customer not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (mfid := self._parse_id(r"/api/manufacturers/(\d+)", path)) is not None:
                if not db.delete_manufacturer(mfid, self.db_path):
                    self._send_error_json("Manufacturer not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (pid := self._parse_id(r"/api/purchases/(\d+)", path)) is not None:
                if not db.delete_purchase_receipt(pid, self.db_path):
                    self._send_error_json("Purchase receipt not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (mid := self._parse_id(r"/api/medicines/(\d+)", path)) is not None:
                if not db.delete_medicine(mid, self.db_path):
                    self._send_error_json("Medicine not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (bid := self._parse_id(r"/api/batches/(\d+)", path)) is not None:
                if not db.delete_batch(bid, self.db_path):
                    self._send_error_json("Batch not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            if (iid := self._parse_id(r"/api/invoices/(\d+)", path)) is not None:
                if not db.delete_invoice(iid, self.db_path):
                    self._send_error_json("Invoice not found.", HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": True})
                return

            self._send_error_json("API endpoint not found.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    db_path: str = db.DEFAULT_DB_PATH,
    seed_sample: bool = True,
) -> Tuple[ThreadingHTTPServer, int]:
    """Initialize DB and create a bound ThreadingHTTPServer (uses next free port if busy)."""
    db.init_db(db_path, seed_sample=seed_sample)
    db.ensure_daily_auto_backup(db_path)

    class BoundHandler(AppRequestHandler):
        pass

    BoundHandler.db_path = db_path

    try:
        srv = ThreadingHTTPServer((host, port), BoundHandler)
    except OSError:
        srv = ThreadingHTTPServer((host, 0), BoundHandler)
    return srv, srv.server_address[1]
