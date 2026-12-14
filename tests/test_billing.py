"""Unit and integration tests for Liveon Pharmaceutical GST Billing App."""

from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import pymupdf

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

import calculator  # noqa: E402
import db  # noqa: E402
import pdf_generator  # noqa: E402
import server  # noqa: E402


class TestCalculator(unittest.TestCase):
    def test_sample_invoice_exact_math(self) -> None:
        items = [
            {"particular": "ELZI-D TAB", "qty": 40, "bonus": 8, "rate": 563.20, "sgst_rate": 2.5, "cgst_rate": 2.5},
            {"particular": "ELZI-M TAB", "qty": 20, "bonus": 4, "rate": 838.09, "sgst_rate": 2.5, "cgst_rate": 2.5},
            {"particular": "ELZOLIV-40 TAB", "qty": 20, "bonus": 4, "rate": 925.25, "sgst_rate": 2.5, "cgst_rate": 2.5},
            {"particular": "LIVCORT 12", "qty": 6, "bonus": 0, "rate": 0, "sgst_rate": 2.5, "cgst_rate": 2.5},
            {"particular": "LIVPANTA-DSR CAP", "qty": 20, "bonus": 0, "rate": 0, "sgst_rate": 2.5, "cgst_rate": 2.5},
            {"particular": "MOBIVAS GB CAP", "qty": 15, "bonus": 0, "rate": 0, "sgst_rate": 2.5, "cgst_rate": 2.5},
        ]
        res = calculator.calculate_invoice(items)
        self.assertAlmostEqual(res["items"][0]["line_total"], 22528.0)
        self.assertAlmostEqual(res["items"][0]["sgst_amount"], 563.2)
        self.assertAlmostEqual(res["items"][0]["total_amount"], 23654.4)

        self.assertAlmostEqual(res["items"][1]["line_total"], 16761.8)
        self.assertAlmostEqual(res["items"][1]["sgst_amount"], 419.045)
        self.assertAlmostEqual(res["items"][1]["total_amount"], 17599.89)

        self.assertAlmostEqual(res["items"][2]["line_total"], 18505.0)
        self.assertAlmostEqual(res["items"][2]["sgst_amount"], 462.625)
        self.assertAlmostEqual(res["items"][2]["total_amount"], 19430.25)

        self.assertAlmostEqual(res["subtotal"], 57794.8)
        self.assertAlmostEqual(res["total_cgst"], 1444.87)
        self.assertAlmostEqual(res["total_sgst"], 1444.87)
        self.assertEqual(res["total_value"], 60685)
        self.assertEqual(res["amount_in_words"], "Rupees Sixty Thousand Six Hundred Eighty Five Only")

    def test_indian_words(self) -> None:
        self.assertEqual(calculator.number_to_words_inr(0), "Rupees Zero Only")
        self.assertEqual(calculator.number_to_words_inr(125430), "Rupees One Lakh Twenty Five Thousand Four Hundred Thirty Only")
        self.assertEqual(calculator.number_to_words_inr(10500000), "Rupees One Crore Five Lakh Only")


class TestDatabaseAndServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.srv, self.port = server.create_server(host="127.0.0.1", port=0, db_path=self.db_path, seed_sample=True)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.opener = self._make_opener()
        self._req("/api/auth/login", method="POST", body={"username": "admin", "password": "admin123"})

    def _make_opener(self):
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.tmpdir.cleanup()

    def _req(self, path: str, method: str = "GET", body: dict | None = None, opener=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        active_opener = opener or self.opener
        with active_opener.open(req, timeout=5) as resp:
            ct = resp.headers.get("Content-Type", "")
            raw = resp.read()
            if "application/json" in ct:
                return resp.status, json.loads(raw.decode("utf-8"))
            return resp.status, raw

    def test_seeded_sample_invoice_and_pdf(self) -> None:
        status, invoices = self._req("/api/invoices")
        self.assertEqual(status, 200)
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0]["invoice_number"], "523")
        self.assertEqual(invoices[0]["total_value"], 60685)

        status, pdf_bytes = self._req(f"/api/invoices/{invoices[0]['id']}/pdf")
        self.assertEqual(status, 200)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 1)
        txt = doc[0].get_text().replace("\xa0", " ").replace("\u2010", "-")
        self.assertIn("M/S Liveon Pharmaceutical", txt)
        self.assertIn("DEE-TEE ENTERPRISES", txt)
        self.assertIn("ELZI-D TAB", txt)
        self.assertIn("60685", txt)
        self.assertIn("Rupees Sixty Thousand Six Hundred Eighty Five Only", txt)
        doc.close()

    def test_customer_medicine_batches_and_custom_rates_flow(self) -> None:
        # 1. Add a new customer/distributor
        status, cust = self._req(
            "/api/customers",
            method="POST",
            body={
                "name": "KASHMIR MEDICOS",
                "address_line1": "Lal Chowk",
                "address_line2": "Srinagar-190001",
                "phone": "9900112233",
                "dl_no": "JK-SGR-9988",
                "gstin": "01ABCDE1234F1Z5",
            },
        )
        self.assertEqual(status, 201)

        # 2. Add a new medicine with an initial batch
        status, med = self._req(
            "/api/medicines",
            method="POST",
            body={
                "name": "CEFIX-200 TAB",
                "hsn_code": "30042019",
                "unit": "BOX",
                "default_sgst": 6.0,
                "default_cgst": 6.0,
                "default_rate": 450.0,
                "batch_no": "CFX-01",
                "mrp": 720,
                "expiry_date": "Nov-28",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(len(med["batches"]), 1)

        # 3. Add a second batch with different batch number, MRP, Rev MRP, and Expiry
        status, batch2 = self._req(
            "/api/batches",
            method="POST",
            body={
                "medicine_id": med["id"],
                "batch_no": "CFX-02",
                "mrp": 780,
                "rev_mrp": 750,
                "expiry_date": "Mar-29",
            },
        )
        self.assertEqual(status, 201)

        # 4. Create two invoices for different customers with different rate, qty, bonus
        status, inv1 = self._req(
            "/api/invoices",
            method="POST",
            body={
                "invoice_number": "524",
                "invoice_date": "09-11-2026",
                "customer_id": cust["id"],
                "items": [
                    {
                        "medicine_id": med["id"],
                        "batch_id": batch2["id"],
                        "particular": med["name"],
                        "batch_no": batch2["batch_no"],
                        "hsn_code": med["hsn_code"],
                        "qty": 10,
                        "unit": "BOX",
                        "bonus": 2,
                        "mrp": 780,
                        "rev_mrp": 750,
                        "expiry_date": "Mar-29",
                        "rate": 420.00,
                        "sgst_rate": 6.0,
                        "cgst_rate": 6.0,
                    }
                ],
            },
        )
        self.assertEqual(status, 201)
        # 10 * 420 = 4200; SGST 6% = 252; CGST 6% = 252; Total Value = 4704
        self.assertEqual(inv1["subtotal"], 4200.0)
        self.assertEqual(inv1["total_cgst"], 252.0)
        self.assertEqual(inv1["total_sgst"], 252.0)
        self.assertEqual(inv1["total_value"], 4704)

        # Verify next invoice number auto-incremented to 525
        _, settings = self._req("/api/settings")
        self.assertEqual(settings["next_invoice_number"], 525)

        # Verify customer last-rates helper returns 420.0
        _, last_rates = self._req(f"/api/customers/{cust['id']}/last-rates")
        self.assertEqual(last_rates[str(med["id"])]["rate"], 420.0)

    def test_multipage_pdf_generation(self) -> None:
        # 16 items should span 2 landscape pages cleanly
        items = [
            {
                "particular": f"MEDICINE-{i}",
                "batch_no": f"B{i:03d}",
                "hsn_code": "30049099",
                "qty": 5,
                "unit": "BOX",
                "bonus": 1,
                "mrp": 500,
                "expiry_date": "Dec-28",
                "rate": 300.0,
                "sgst_rate": 2.5,
                "cgst_rate": 2.5,
            }
            for i in range(1, 17)
        ]
        inv = {
            "invoice_number": "999",
            "invoice_date": "10-11-2026",
            "customer_name": "TEST PHARMA",
            "items": items,
        }
        pdf_bytes = pdf_generator.generate_invoice_pdf_bytes(inv, db.get_settings(self.db_path))
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(len(doc), 2)
        p0 = doc[0].get_text().replace("\xa0", " ").replace("\u2010", "-")
        p1 = doc[1].get_text().replace("\xa0", " ").replace("\u2010", "-")
        self.assertIn("Page 1 of 2", p0)
        self.assertIn("Page 2 of 2", p1)
        self.assertIn("Total Value", p1)
        doc.close()

    def test_stock_tracking_and_invoice_reversals(self) -> None:
        # Check seeded stock (ELZI-D TAB: 150 opening - (40 + 8) = 102)
        _, stock = self._req("/api/stock")
        elzi_d = next(r for r in stock if r["particular"] == "ELZI-D TAB")
        self.assertEqual(elzi_d["stock_qty"], 102.0)

        # Add purchase stock (+48 -> 150)
        status, updated = self._req(
            "/api/stock/adjust",
            method="POST",
            body={
                "batch_id": elzi_d["batch_id"],
                "change_qty": 48,
                "movement_type": "PURCHASE",
                "reference": "PO-101",
                "notes": "Restock",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["stock_qty"], 150.0)

        # Create invoice deducting 10 qty + 2 bonus = 12 (150 - 12 = 138)
        _, customers = self._req("/api/customers")
        _, inv = self._req(
            "/api/invoices",
            method="POST",
            body={
                "invoice_number": "600",
                "invoice_date": "12-11-2026",
                "customer_id": customers[0]["id"],
                "items": [
                    {
                        "medicine_id": elzi_d["medicine_id"],
                        "batch_id": elzi_d["batch_id"],
                        "particular": "ELZI-D TAB",
                        "batch_no": elzi_d["batch_no"],
                        "hsn_code": elzi_d["hsn_code"],
                        "qty": 10,
                        "unit": "BOX",
                        "bonus": 2,
                        "mrp": elzi_d["mrp"],
                        "expiry_date": elzi_d["expiry_date"],
                        "rate": 550.0,
                        "sgst_rate": 2.5,
                        "cgst_rate": 2.5,
                    }
                ],
            },
        )
        _, stock = self._req("/api/stock")
        elzi_d = next(r for r in stock if r["particular"] == "ELZI-D TAB")
        self.assertEqual(elzi_d["stock_qty"], 138.0)

        # Update invoice to qty 5 + bonus 1 = 6 (should be 150 - 6 = 144)
        self._req(
            f"/api/invoices/{inv['id']}",
            method="PUT",
            body={
                "invoice_number": "600",
                "invoice_date": "12-11-2026",
                "customer_id": customers[0]["id"],
                "items": [
                    {
                        "medicine_id": elzi_d["medicine_id"],
                        "batch_id": elzi_d["batch_id"],
                        "particular": "ELZI-D TAB",
                        "batch_no": elzi_d["batch_no"],
                        "hsn_code": elzi_d["hsn_code"],
                        "qty": 5,
                        "unit": "BOX",
                        "bonus": 1,
                        "mrp": elzi_d["mrp"],
                        "expiry_date": elzi_d["expiry_date"],
                        "rate": 550.0,
                        "sgst_rate": 2.5,
                        "cgst_rate": 2.5,
                    }
                ],
            },
        )
        _, stock = self._req("/api/stock")
        elzi_d = next(r for r in stock if r["particular"] == "ELZI-D TAB")
        self.assertEqual(elzi_d["stock_qty"], 144.0)

        # Enable strict stock enforcement and verify oversell returns 400
        settings = db.get_settings(self.db_path)
        settings["allow_negative_stock"] = False
        self._req("/api/settings", method="PUT", body=settings)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req(
                "/api/invoices",
                method="POST",
                body={
                    "invoice_number": "601",
                    "invoice_date": "13-11-2026",
                    "customer_id": customers[0]["id"],
                    "items": [
                        {
                            "medicine_id": elzi_d["medicine_id"],
                            "batch_id": elzi_d["batch_id"],
                            "particular": "ELZI-D TAB",
                            "batch_no": elzi_d["batch_no"],
                            "hsn_code": elzi_d["hsn_code"],
                            "qty": 500,
                            "unit": "BOX",
                            "bonus": 0,
                            "mrp": elzi_d["mrp"],
                            "expiry_date": elzi_d["expiry_date"],
                            "rate": 550.0,
                            "sgst_rate": 2.5,
                            "cgst_rate": 2.5,
                        }
                    ],
                },
            )
        self.assertEqual(ctx.exception.code, 400)

        # Delete invoice 600 -> restores back to 150
        self._req(f"/api/invoices/{inv['id']}", method="DELETE")
        _, stock = self._req("/api/stock")
        elzi_d = next(r for r in stock if r["particular"] == "ELZI-D TAB")
        self.assertEqual(elzi_d["stock_qty"], 150.0)

        _, movements = self._req(f"/api/stock/movements?batch_id={elzi_d['batch_id']}")
        self.assertGreaterEqual(len(movements), 5)

    def test_gst_reports_json_csv_and_pdf(self) -> None:
        _, cust = self._req(
            "/api/customers",
            method="POST",
            body={"name": "VALLEY PHARMA", "gstin": "01ZZZZZ9999Z1Z1"},
        )
        self._req(
            "/api/invoices",
            method="POST",
            body={
                "invoice_number": "700",
                "invoice_date": "01-12-2026",
                "customer_id": cust["id"],
                "items": [
                    {
                        "particular": "TEST-MED",
                        "batch_no": "TM-1",
                        "hsn_code": "30049099",
                        "qty": 10,
                        "unit": "BOX",
                        "bonus": 0,
                        "mrp": 200,
                        "expiry_date": "Dec-28",
                        "rate": 100.0,
                        "sgst_rate": 6.0,
                        "cgst_rate": 6.0,
                    }
                ],
            },
        )

        # Full GST report includes #523 (57794.8) + #700 (1000)
        status, rep = self._req("/api/reports/gst")
        self.assertEqual(status, 200)
        self.assertEqual(rep["summary"]["invoice_count"], 2)
        self.assertAlmostEqual(rep["summary"]["taxable_total"], 58794.8)
        self.assertEqual(len(rep["rate_summary"]), 2)  # 5% slab and 12% slab
        self.assertGreaterEqual(len(rep["hsn_summary"]), 3)

        # Date-filtered report only includes #700
        _, dec_rep = self._req("/api/reports/gst?from=01-12-2026&to=31-12-2026")
        self.assertEqual(dec_rep["summary"]["invoice_count"], 1)
        self.assertEqual(dec_rep["invoices_register"][0]["invoice_number"], "700")

        # CSV export
        status, csv_bytes = self._req("/api/reports/gst/csv?section=hsn")
        self.assertEqual(status, 200)
        csv_text = csv_bytes.decode("utf-8-sig")
        self.assertIn("HSN Code", csv_text)
        self.assertIn("30049099", csv_text)

        # PDF export
        status, pdf_bytes = self._req("/api/reports/gst/pdf")
        self.assertEqual(status, 200)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        txt = doc[0].get_text().replace("\xa0", " ").replace("\u2010", "-")
        self.assertIn("GST SALES REPORT", txt)
        self.assertIn("Sales GST Register", txt)
        self.assertIn("HSN-wise Summary", txt)
        doc.close()

    def test_manufacturer_stock_in_new_batches(self) -> None:
        _, meds = self._req("/api/medicines")
        elzi_d = next(m for m in meds if m["name"] == "ELZI-D TAB")

        # Receive a new batch from a pharmaceutical manufacturing company
        status, rec = self._req(
            "/api/purchases",
            method="POST",
            body={
                "manufacturer_name": "Cipla Formulations Ltd.",
                "bill_number": "CPL-2026-88",
                "receipt_date": "08-12-2026",
                "notes": "Fresh batch shipment",
                "items": [
                    {
                        "medicine_id": elzi_d["id"],
                        "batch_no": "YT9999",
                        "mrp": 900,
                        "rev_mrp": 880,
                        "expiry_date": "Dec-29",
                        "qty": 50,
                        "free_qty": 10,
                        "purchase_rate": 400.0,
                        "default_rate": 645.0,
                        "gst_rate": 5.0,
                    }
                ],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(rec["manufacturer_name"], "Cipla Formulations Ltd.")
        self.assertAlmostEqual(rec["subtotal"], 20000.0)
        self.assertAlmostEqual(rec["total_gst"], 1000.0)
        self.assertAlmostEqual(rec["total_amount"], 21000.0)

        # Verify manufacturer was created and new batch appears in stock with 60 units (50 + 10 free) and its own sale rate
        _, mfgs = self._req("/api/manufacturers")
        self.assertTrue(any(m["name"] == "Cipla Formulations Ltd." for m in mfgs))

        _, stock = self._req("/api/stock")
        new_b = next(r for r in stock if r["batch_no"] == "YT9999")
        self.assertEqual(new_b["stock_qty"], 60.0)
        self.assertEqual(new_b["mrp"], 900.0)
        self.assertEqual(new_b["rev_mrp"], 880.0)
        self.assertEqual(new_b["default_rate"], 645.0)
        self.assertEqual(new_b["expiry_date"], "Dec-29")
        self.assertEqual(new_b["manufacturer_name"], "Cipla Formulations Ltd.")

        # Duplicate new batch number for same medicine should fail cleanly with 400
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req(
                "/api/purchases",
                method="POST",
                body={
                    "manufacturer_name": "Cipla Formulations Ltd.",
                    "bill_number": "CPL-2026-89",
                    "receipt_date": "08-12-2026",
                    "items": [
                        {
                            "medicine_id": elzi_d["id"],
                            "batch_no": "YT9999",
                            "mrp": 900,
                            "expiry_date": "Dec-29",
                            "qty": 10,
                        }
                    ],
                },
            )
        self.assertEqual(ctx.exception.code, 400)

        # Restocking the existing batch by batch_id adds stock cleanly
        status, rec2 = self._req(
            "/api/purchases",
            method="POST",
            body={
                "manufacturer_name": "Cipla Formulations Ltd.",
                "bill_number": "CPL-2026-90",
                "receipt_date": "08-12-2026",
                "items": [
                    {
                        "medicine_id": elzi_d["id"],
                        "batch_id": new_b["batch_id"],
                        "qty": 20,
                        "free_qty": 5,
                        "purchase_rate": 400.0,
                        "gst_rate": 5.0,
                    }
                ],
            },
        )
        self.assertEqual(status, 201)
        _, stock = self._req("/api/stock")
        new_b = next(r for r in stock if r["batch_no"] == "YT9999")
        self.assertEqual(new_b["stock_qty"], 85.0)

        # Deleting rec2 reverses its 25 units back to 60
        self._req(f"/api/purchases/{rec2['id']}", method="DELETE")
        _, stock = self._req("/api/stock")
        new_b = next(r for r in stock if r["batch_no"] == "YT9999")
        self.assertEqual(new_b["stock_qty"], 60.0)

    def test_authentication_and_user_roles(self) -> None:
        anon = self._make_opener()
        # Public /api/auth/me reports unauthenticated + default admin hint
        st, me = self._req("/api/auth/me", opener=anon)
        self.assertEqual(st, 200)
        self.assertFalse(me["authenticated"])
        self.assertTrue(me["has_default_admin"])

        # Protected endpoints reject unauthenticated requests with 401
        for protected in ("/api/invoices", "/api/customers", "/api/stock", "/api/reports/gst", "/api/settings"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req(protected, opener=anon)
            self.assertEqual(ctx.exception.code, 401)

        # Wrong password returns 401
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/auth/login", method="POST", body={"username": "admin", "password": "wrong"}, opener=anon)
        self.assertEqual(ctx.exception.code, 401)

        # Admin creates a staff account
        st, staff_user = self._req(
            "/api/users",
            method="POST",
            body={"username": "billing1", "full_name": "Billing Staff", "role": "staff", "password": "staffpass"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(staff_user["role"], "staff")

        # Staff can log in and read invoices, but cannot manage users or update company settings (403)
        staff_opener = self._make_opener()
        st, login_res = self._req(
            "/api/auth/login", method="POST", body={"username": "billing1", "password": "staffpass"}, opener=staff_opener
        )
        self.assertEqual(st, 200)
        self.assertEqual(login_res["user"]["username"], "billing1")
        st, _ = self._req("/api/invoices", opener=staff_opener)
        self.assertEqual(st, 200)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/users", opener=staff_opener)
        self.assertEqual(ctx.exception.code, 403)

        # Admin changes default password -> clears default hint, old password fails, new works
        self._req("/api/auth/change-password", method="POST", body={"current_password": "admin123", "new_password": "NewStrongPass99"})
        _, me_after = self._req("/api/auth/me", opener=anon)
        self.assertFalse(me_after["has_default_admin"])

        # Logout invalidates session
        self._req("/api/auth/logout", method="POST", body={}, opener=staff_opener)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/invoices", opener=staff_opener)
        self.assertEqual(ctx.exception.code, 401)

    def test_backup_and_restore_flow(self) -> None:
        # Daily auto-backup is created automatically when server starts
        st, b_list = self._req("/api/backups")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(b_list["backups"]), 1)
        self.assertTrue(any(b["filename"].endswith("_auto.db") for b in b_list["backups"]))

        # Manual backup + download live snapshot
        st, created = self._req("/api/backups", method="POST", body={"label": "manual"})
        self.assertEqual(st, 201)
        self.assertTrue(created["filename"].endswith("_manual.db"))

        st, live_bytes = self._req("/api/backups/download-live")
        self.assertEqual(st, 200)
        self.assertTrue(live_bytes.startswith(b"SQLite format 3\x00"))

        st, dl_bytes = self._req(f"/api/backups/download/{created['filename']}")
        self.assertEqual(st, 200)
        self.assertTrue(dl_bytes.startswith(b"SQLite format 3\x00"))

        # Add a customer after the backup, then restore the backup -> customer should disappear
        self._req("/api/customers", method="POST", body={"name": "TEMP POST-BACKUP CUST"})
        _, custs_before = self._req("/api/customers")
        self.assertTrue(any(c["name"] == "TEMP POST-BACKUP CUST" for c in custs_before))

        st, res = self._req("/api/backups/restore", method="POST", body={"filename": created["filename"]})
        self.assertEqual(st, 200)
        self.assertTrue(res["restored"])
        self.assertIsNotNone(res["safety_backup"])

        _, custs_after = self._req("/api/customers")
        self.assertFalse(any(c["name"] == "TEMP POST-BACKUP CUST" for c in custs_after))

        # Restore via uploaded base64 bytes after another edit
        self._req("/api/customers", method="POST", body={"name": "TEMP UPLOAD TEST"})
        st, res2 = self._req(
            "/api/backups/restore",
            method="POST",
            body={"content_base64": base64.b64encode(live_bytes).decode("ascii")},
        )
        self.assertEqual(st, 200)
        _, custs_after2 = self._req("/api/customers")
        self.assertFalse(any(c["name"] == "TEMP UPLOAD TEST" for c in custs_after2))

        # Reject invalid non-SQLite file upload with 400
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req(
                "/api/backups/restore",
                method="POST",
                body={"content_base64": base64.b64encode(b"not a sqlite file").decode("ascii")},
            )
        self.assertEqual(ctx.exception.code, 400)

        # Delete manual backup
        st, del_res = self._req(f"/api/backups/{created['filename']}", method="DELETE")
        self.assertEqual(st, 200)
        self.assertTrue(del_res["deleted"])


if __name__ == "__main__":
    unittest.main()
