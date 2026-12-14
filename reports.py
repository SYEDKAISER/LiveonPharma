"""GST sales register, HSN summary, tax-slab summary, CSV export, and PDF report generator."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

import pymupdf

import db
from calculator import fmt_num
from pdf_generator import (
    COLOR_BLACK,
    COLOR_HEADER_BOX,
    COLOR_NAVY,
    COLOR_TABLE_HEADER,
    COLOR_WHITE,
    _draw_text_aligned,
    _load_fonts,
)


def parse_flexible_date(value: Optional[str]) -> Optional[date]:
    """Parse DD-MM-YYYY or YYYY-MM-DD into a date object."""
    if not value:
        return None
    txt = value.strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def _r2(val: Any) -> float:
    return float(Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _r3(val: Any) -> float:
    return float(Decimal(str(val or 0)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def build_gst_report(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    customer_id: Optional[int] = None,
    db_path: str = db.DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Aggregate saved invoices and items into GSTR-1-ready tables."""
    d_from = parse_flexible_date(from_date)
    d_to = parse_flexible_date(to_date)

    with db.db_session(db_path) as conn:
        inv_rows = [dict(r) for r in conn.execute("SELECT * FROM invoices ORDER BY id ASC").fetchall()]
        item_rows = [dict(r) for r in conn.execute("SELECT * FROM invoice_items ORDER BY invoice_id ASC, line_order ASC").fetchall()]

    items_by_inv: Dict[int, List[Dict[str, Any]]] = {}
    for it in item_rows:
        items_by_inv.setdefault(it["invoice_id"], []).append(it)

    filtered_invoices: List[Dict[str, Any]] = []
    for inv in inv_rows:
        if customer_id is not None and inv.get("customer_id") != int(customer_id):
            continue
        inv_d = parse_flexible_date(inv.get("invoice_date"))
        if d_from and inv_d and inv_d < d_from:
            continue
        if d_to and inv_d and inv_d > d_to:
            continue
        if (d_from or d_to) and inv_d is None:
            continue
        inv["_parsed_date"] = inv_d
        filtered_invoices.append(inv)

    filtered_invoices.sort(
        key=lambda x: (x["_parsed_date"] or date.min, int(x["invoice_number"]) if str(x["invoice_number"]).isdigit() else 0, x["id"])
    )

    invoices_register: List[Dict[str, Any]] = []
    hsn_map: Dict[Tuple[str, str, float], Dict[str, Any]] = {}
    rate_map: Dict[Tuple[float, float], Dict[str, Any]] = {}
    cust_map: Dict[Tuple[str, str], Dict[str, Any]] = {}

    sum_taxable = Decimal("0")
    sum_cgst = Decimal("0")
    sum_sgst = Decimal("0")
    sum_grand = 0
    total_lines = 0

    for inv in filtered_invoices:
        inv_sub = _r2(inv["subtotal"])
        inv_cgst = _r2(inv["total_cgst"])
        inv_sgst = _r2(inv["total_sgst"])
        inv_gst = _r2(inv_cgst + inv_sgst)
        inv_total = int(inv["total_value"])
        raw_inv = _r2(inv_sub + inv_cgst + inv_sgst)
        round_off = _r2(inv_total - raw_inv)

        sum_taxable += Decimal(str(inv_sub))
        sum_cgst += Decimal(str(inv_cgst))
        sum_sgst += Decimal(str(inv_sgst))
        sum_grand += inv_total

        invoices_register.append(
            {
                "id": inv["id"],
                "invoice_number": inv["invoice_number"],
                "invoice_date": inv["invoice_date"],
                "customer_name": inv["customer_name"],
                "customer_gstin": inv.get("customer_gstin", ""),
                "taxable_total": inv_sub,
                "total_cgst": inv_cgst,
                "total_sgst": inv_sgst,
                "total_gst": inv_gst,
                "round_off": round_off,
                "total_value": inv_total,
            }
        )

        ckey = (inv["customer_name"], inv.get("customer_gstin", ""))
        cent = cust_map.setdefault(
            ckey,
            {
                "customer_name": inv["customer_name"],
                "customer_gstin": inv.get("customer_gstin", ""),
                "invoice_count": 0,
                "taxable_value": 0.0,
                "total_cgst": 0.0,
                "total_sgst": 0.0,
                "total_gst": 0.0,
                "total_value": 0,
            },
        )
        cent["invoice_count"] += 1
        cent["taxable_value"] = _r2(cent["taxable_value"] + inv_sub)
        cent["total_cgst"] = _r2(cent["total_cgst"] + inv_cgst)
        cent["total_sgst"] = _r2(cent["total_sgst"] + inv_sgst)
        cent["total_gst"] = _r2(cent["total_gst"] + inv_gst)
        cent["total_value"] += inv_total

        for it in items_by_inv.get(inv["id"], []):
            total_lines += 1
            hsn = (it.get("hsn_code") or "UNSPECIFIED").strip()
            unit = (it.get("unit") or "BOX").strip()
            sgst_r = float(it.get("sgst_rate") or 0)
            cgst_r = float(it.get("cgst_rate") or 0)
            comb_r = round(sgst_r + cgst_r, 2)

            lt = float(it.get("line_total") or 0)
            sa = float(it.get("sgst_amount") or 0)
            ca = float(it.get("cgst_amount") or 0)
            ta = float(it.get("total_amount") or 0)
            qty = float(it.get("qty") or 0)
            bonus = float(it.get("bonus") or 0)

            hkey = (hsn, unit, comb_r)
            hent = hsn_map.setdefault(
                hkey,
                {
                    "hsn_code": hsn,
                    "unit": unit,
                    "gst_rate": comb_r,
                    "particulars": set(),
                    "total_qty": 0.0,
                    "total_bonus": 0.0,
                    "taxable_value": 0.0,
                    "cgst_amount": 0.0,
                    "sgst_amount": 0.0,
                    "total_gst": 0.0,
                    "total_amount": 0.0,
                },
            )
            hent["particulars"].add(it["particular"])
            hent["total_qty"] = _r3(hent["total_qty"] + qty)
            hent["total_bonus"] = _r3(hent["total_bonus"] + bonus)
            hent["taxable_value"] = _r2(hent["taxable_value"] + lt)
            hent["cgst_amount"] = _r2(hent["cgst_amount"] + ca)
            hent["sgst_amount"] = _r2(hent["sgst_amount"] + sa)
            hent["total_gst"] = _r2(hent["total_gst"] + ca + sa)
            hent["total_amount"] = _r2(hent["total_amount"] + ta)

            rkey = (sgst_r, cgst_r)
            rent = rate_map.setdefault(
                rkey,
                {
                    "gst_label": f"{fmt_num(comb_r)}% ({fmt_num(cgst_r)}% CGST + {fmt_num(sgst_r)}% SGST)",
                    "gst_rate": comb_r,
                    "sgst_rate": sgst_r,
                    "cgst_rate": cgst_r,
                    "line_count": 0,
                    "taxable_value": 0.0,
                    "cgst_amount": 0.0,
                    "sgst_amount": 0.0,
                    "total_gst": 0.0,
                    "total_amount": 0.0,
                },
            )
            rent["line_count"] += 1
            rent["taxable_value"] = _r2(rent["taxable_value"] + lt)
            rent["cgst_amount"] = _r2(rent["cgst_amount"] + ca)
            rent["sgst_amount"] = _r2(rent["sgst_amount"] + sa)
            rent["total_gst"] = _r2(rent["total_gst"] + ca + sa)
            rent["total_amount"] = _r2(rent["total_amount"] + ta)

    hsn_summary = []
    for h in sorted(hsn_map.values(), key=lambda x: (x["hsn_code"], x["gst_rate"])):
        parts_list = sorted(h.pop("particulars"))
        h["description"] = ", ".join(parts_list[:4]) + ("..." if len(parts_list) > 4 else "")
        hsn_summary.append(h)

    rate_summary = sorted(rate_map.values(), key=lambda x: x["gst_rate"])
    customer_summary = sorted(cust_map.values(), key=lambda x: (-x["total_value"], x["customer_name"]))

    taxable_f = _r2(sum_taxable)
    cgst_f = _r2(sum_cgst)
    sgst_f = _r2(sum_sgst)
    gst_f = _r2(sum_cgst + sum_sgst)

    return {
        "filters": {
            "from_date": d_from.strftime("%d-%m-%Y") if d_from else "",
            "to_date": d_to.strftime("%d-%m-%Y") if d_to else "",
            "customer_id": customer_id,
        },
        "summary": {
            "invoice_count": len(invoices_register),
            "item_count": total_lines,
            "taxable_total": taxable_f,
            "total_cgst": cgst_f,
            "total_sgst": sgst_f,
            "total_gst": gst_f,
            "grand_total": sum_grand,
        },
        "invoices_register": invoices_register,
        "hsn_summary": hsn_summary,
        "rate_summary": rate_summary,
        "customer_summary": customer_summary,
    }


def gst_report_to_csv(report: Dict[str, Any], section: str = "invoices") -> bytes:
    """Export one section of the GST report as UTF-8 BOM CSV bytes for Excel."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    if section == "hsn":
        writer.writerow(["HSN Code", "Description", "Unit", "GST Rate %", "Qty", "Bonus", "Taxable Value", "CGST", "SGST", "Total GST", "Total Amount"])
        for row in report["hsn_summary"]:
            writer.writerow([
                row["hsn_code"],
                row["description"],
                row["unit"],
                row["gst_rate"],
                row["total_qty"],
                row["total_bonus"],
                row["taxable_value"],
                row["cgst_amount"],
                row["sgst_amount"],
                row["total_gst"],
                row["total_amount"],
            ])
    elif section == "rates":
        writer.writerow(["GST Slab", "GST %", "CGST %", "SGST %", "Line Items", "Taxable Value", "CGST", "SGST", "Total GST", "Total Amount"])
        for row in report["rate_summary"]:
            writer.writerow([
                row["gst_label"],
                row["gst_rate"],
                row["cgst_rate"],
                row["sgst_rate"],
                row["line_count"],
                row["taxable_value"],
                row["cgst_amount"],
                row["sgst_amount"],
                row["total_gst"],
                row["total_amount"],
            ])
    elif section == "customers":
        writer.writerow(["Customer / Distributor", "GSTIN", "Invoices", "Taxable Value", "CGST", "SGST", "Total GST", "Total Value"])
        for row in report["customer_summary"]:
            writer.writerow([
                row["customer_name"],
                row["customer_gstin"],
                row["invoice_count"],
                row["taxable_value"],
                row["total_cgst"],
                row["total_sgst"],
                row["total_gst"],
                row["total_value"],
            ])
    else:
        writer.writerow(["Invoice #", "Date", "Customer / Distributor", "Customer GSTIN", "Taxable Total", "CGST", "SGST", "Total GST", "Round Off", "Total Value"])
        for row in report["invoices_register"]:
            writer.writerow([
                row["invoice_number"],
                row["invoice_date"],
                row["customer_name"],
                row["customer_gstin"],
                row["taxable_total"],
                row["total_cgst"],
                row["total_sgst"],
                row["total_gst"],
                row["round_off"],
                row["total_value"],
            ])

    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def generate_gst_report_pdf_bytes(report: Dict[str, Any], settings: Dict[str, Any]) -> bytes:
    """Generate a clean multi-section Landscape GST Sales & HSN Report PDF."""
    page_w, page_h = 792.0, 612.0
    left, right = 24.0, 768.0
    doc = pymupdf.open()

    def new_page(title_suffix: str = "") -> Tuple[pymupdf.Page, str, str, pymupdf.Font, pymupdf.Font, float]:
        page = doc.new_page(width=page_w, height=page_h)
        f_reg, f_bold, fo_reg, fo_bold = _load_fonts(page)
        page.insert_text(
            pymupdf.Point(left, 36.0),
            settings.get("company_name", "M/S Liveon Pharmaceutical"),
            fontname=f_bold,
            fontsize=14.5,
            color=COLOR_NAVY,
        )
        page.insert_text(
            pymupdf.Point(left, 50.0),
            f"GSTIN: {settings.get('gstin', '')}  |  DL No: {settings.get('dl_no', '')}  |  Phone: {settings.get('phone', '')}",
            fontname=f_reg,
            fontsize=8.5,
            color=COLOR_BLACK,
        )
        f_from = report["filters"].get("from_date") or "Beginning"
        f_to = report["filters"].get("to_date") or "All Dates"
        _draw_text_aligned(
            page,
            440,
            right,
            36.0,
            f"GST SALES REPORT{title_suffix}",
            f_bold,
            fo_bold,
            12.0,
            COLOR_NAVY,
            align="right",
        )
        _draw_text_aligned(
            page,
            440,
            right,
            50.0,
            f"Period: {f_from} to {f_to}",
            f_reg,
            fo_reg,
            8.5,
            COLOR_BLACK,
            align="right",
        )
        page.draw_line(pymupdf.Point(left, 58.0), pymupdf.Point(right, 58.0), color=COLOR_HEADER_BOX, width=1.2)
        return page, f_reg, f_bold, fo_reg, fo_bold, 72.0

    def draw_table(
        page: pymupdf.Page,
        y: float,
        section_title: str,
        cols: List[Tuple[str, float, str]],
        rows_data: List[List[str]],
        f_reg: str,
        f_bold: str,
        fo_reg: pymupdf.Font,
        fo_bold: pymupdf.Font,
        totals_row: Optional[List[str]] = None,
    ) -> Tuple[pymupdf.Page, float]:
        nonlocal f_reg_g, f_bold_g, fo_reg_g, fo_bold_g
        if y > page_h - 90:
            page, f_reg, f_bold, fo_reg, fo_bold, y = new_page(" (Cont.)")
            f_reg_g, f_bold_g, fo_reg_g, fo_bold_g = f_reg, f_bold, fo_reg, fo_bold

        page.insert_text(pymupdf.Point(left, y + 10), section_title, fontname=f_bold, fontsize=10.0, color=COLOR_NAVY)
        y += 16.0

        def draw_header(curr_page: pymupdf.Page, curr_y: float) -> float:
            curr_page.draw_rect(pymupdf.Rect(left, curr_y, right, curr_y + 18.0), color=COLOR_BLACK, fill=COLOR_TABLE_HEADER, width=0.6)
            x = left
            for label, w, align in cols:
                _draw_text_aligned(curr_page, x, x + w, curr_y + 12.5, label, f_bold, fo_bold, 8.2, COLOR_WHITE, align=align)
                x += w
            return curr_y + 18.0

        y = draw_header(page, y)

        all_rows = list(rows_data)
        if totals_row:
            all_rows.append(totals_row)

        if not all_rows:
            page.draw_rect(pymupdf.Rect(left, y, right, y + 16.0), color=COLOR_BLACK, width=0.5)
            page.insert_text(pymupdf.Point(left + 6, y + 11.5), "No records in selected period.", fontname=f_reg, fontsize=8.2, color=COLOR_BLACK)
            return page, y + 24.0

        for idx, row_vals in enumerate(all_rows):
            if y > page_h - 42:
                page, f_reg, f_bold, fo_reg, fo_bold, y = new_page(" (Cont.)")
                f_reg_g, f_bold_g, fo_reg_g, fo_bold_g = f_reg, f_bold, fo_reg, fo_bold
                y = draw_header(page, y)

            is_total = totals_row is not None and idx == len(all_rows) - 1
            fill_c = (0.93, 0.95, 0.98) if is_total else None
            page.draw_rect(pymupdf.Rect(left, y, right, y + 15.0), color=COLOR_BLACK, fill=fill_c, width=0.5)
            x = left
            fn = f_bold if is_total else f_reg
            fo = fo_bold if is_total else fo_reg
            for (_, w, align), val in zip(cols, row_vals):
                _draw_text_aligned(page, x, x + w, y + 11.0, val, fn, fo, 8.0, COLOR_BLACK, align=align)
                x += w
            y += 15.0

        return page, y + 16.0

    page, f_reg_g, f_bold_g, fo_reg_g, fo_bold_g, y = new_page()

    # KPI Summary strip
    s = report["summary"]
    kpi_items = [
        ("Invoices", str(s["invoice_count"])),
        ("Taxable Total", fmt_num(s["taxable_total"], 2)),
        ("Total CGST", fmt_num(s["total_cgst"], 2)),
        ("Total SGST", fmt_num(s["total_sgst"], 2)),
        ("Total GST", fmt_num(s["total_gst"], 2)),
        ("Grand Total", fmt_num(s["grand_total"], 2)),
    ]
    kpi_w = (right - left) / len(kpi_items)
    for idx, (lbl, val) in enumerate(kpi_items):
        kx0 = left + idx * kpi_w
        page.draw_rect(pymupdf.Rect(kx0, y, kx0 + kpi_w - 4, y + 34), color=COLOR_HEADER_BOX, fill=(0.95, 0.97, 0.99), width=0.7)
        page.insert_text(pymupdf.Point(kx0 + 7, y + 12), lbl, fontname=f_reg_g, fontsize=7.8, color=COLOR_NAVY)
        page.insert_text(pymupdf.Point(kx0 + 7, y + 26), val, fontname=f_bold_g, fontsize=10.5, color=COLOR_BLACK)
    y += 46.0

    # 1. Invoice-wise GST Register
    inv_cols = [
        ("Inv #", 48.0, "left"),
        ("Date", 64.0, "left"),
        ("Customer / Distributor", 214.0, "left"),
        ("GSTIN", 104.0, "left"),
        ("Taxable", 76.0, "right"),
        ("CGST", 60.0, "right"),
        ("SGST", 60.0, "right"),
        ("Total GST", 60.0, "right"),
        ("Total Value", 58.0, "right"),
    ]
    inv_rows = [
        [
            str(r["invoice_number"]),
            str(r["invoice_date"]),
            str(r["customer_name"]),
            str(r["customer_gstin"]),
            fmt_num(r["taxable_total"], 2),
            fmt_num(r["total_cgst"], 2),
            fmt_num(r["total_sgst"], 2),
            fmt_num(r["total_gst"], 2),
            str(r["total_value"]),
        ]
        for r in report["invoices_register"]
    ]
    inv_tot = [
        "TOTAL",
        "",
        f"{s['invoice_count']} Invoices",
        "",
        fmt_num(s["taxable_total"], 2),
        fmt_num(s["total_cgst"], 2),
        fmt_num(s["total_sgst"], 2),
        fmt_num(s["total_gst"], 2),
        str(s["grand_total"]),
    ]
    page, y = draw_table(
        page, y, "1. Sales GST Register (Invoice-wise)", inv_cols, inv_rows, f_reg_g, f_bold_g, fo_reg_g, fo_bold_g, totals_row=inv_tot
    )

    # 2. Tax Rate Summary
    rate_cols = [
        ("GST Slab", 240.0, "left"),
        ("Line Items", 80.0, "right"),
        ("Taxable Value", 110.0, "right"),
        ("CGST", 80.0, "right"),
        ("SGST", 80.0, "right"),
        ("Total GST", 78.0, "right"),
        ("Total Amount", 76.0, "right"),
    ]
    rate_rows = [
        [
            r["gst_label"],
            str(r["line_count"]),
            fmt_num(r["taxable_value"], 2),
            fmt_num(r["cgst_amount"], 2),
            fmt_num(r["sgst_amount"], 2),
            fmt_num(r["total_gst"], 2),
            fmt_num(r["total_amount"], 2),
        ]
        for r in report["rate_summary"]
    ]
    page, y = draw_table(page, y, "2. Tax Rate-wise Summary", rate_cols, rate_rows, f_reg_g, f_bold_g, fo_reg_g, fo_bold_g)

    # 3. HSN-wise Summary
    hsn_cols = [
        ("HSN Code", 70.0, "left"),
        ("Particulars", 190.0, "left"),
        ("Unit", 42.0, "center"),
        ("GST%", 42.0, "right"),
        ("Qty", 46.0, "right"),
        ("Bonus", 44.0, "right"),
        ("Taxable", 76.0, "right"),
        ("CGST", 58.0, "right"),
        ("SGST", 58.0, "right"),
        ("Total GST", 58.0, "right"),
        ("Amount", 60.0, "right"),
    ]
    hsn_rows = [
        [
            r["hsn_code"],
            r["description"],
            r["unit"],
            fmt_num(r["gst_rate"]),
            fmt_num(r["total_qty"]),
            fmt_num(r["total_bonus"]),
            fmt_num(r["taxable_value"], 2),
            fmt_num(r["cgst_amount"], 2),
            fmt_num(r["sgst_amount"], 2),
            fmt_num(r["total_gst"], 2),
            fmt_num(r["total_amount"], 2),
        ]
        for r in report["hsn_summary"]
    ]
    page, y = draw_table(page, y, "3. HSN-wise Summary (GSTR-1 Table 12)", hsn_cols, hsn_rows, f_reg_g, f_bold_g, fo_reg_g, fo_bold_g)

    pdf_bytes = doc.tobytes(deflate=True)
    doc.close()
    return pdf_bytes
