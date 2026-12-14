"""Vector PDF generator matching the exact Liveon Pharmaceutical GST Invoice layout."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

import pymupdf

from calculator import calculate_invoice, fmt_money_summary, fmt_num, fmt_rate

PAGE_W = 792.0
PAGE_H = 612.0

CALIBRI_REG_PATH = r"C:\Windows\Fonts\calibri.ttf"
CALIBRI_BOLD_PATH = r"C:\Windows\Fonts\calibrib.ttf"

COLOR_NAVY = (0x24 / 255.0, 0x40 / 255.0, 0x62 / 255.0)
COLOR_HEADER_BOX = (0.211765, 0.376471, 0.572549)  # #366092
COLOR_TABLE_HEADER = (0.309804, 0.505882, 0.741176)  # #4F81BD
COLOR_BLACK = (0.0, 0.0, 0.0)
COLOR_WHITE = (1.0, 1.0, 1.0)

ROWS_PER_PAGE = 13

# Exact table column boundaries from sample invoice.pdf
COL_X = {
    "sno": (18.8, 58.6),
    "particular": (58.6, 190.0),
    "batch_no": (190.0, 250.3),
    "hsn_code": (250.3, 298.0),
    "qty": (298.0, 341.4),
    "unit": (341.4, 365.2),
    "bonus": (365.2, 397.3),
    "mrp": (397.3, 423.1),
    "rev_mrp": (423.1, 456.4),
    "expiry": (456.4, 489.1),
    "rate": (489.1, 525.0),
    "total": (525.0, 560.8),
    "sgst_rate": (560.8, 593.0),
    "sgst_amt": (593.0, 633.7),
    "cgst_rate": (633.7, 665.8),
    "cgst_amt": (665.8, 705.9),
    "total_amt": (705.9, 770.8),
}

TABLE_LEFT = 18.8
TABLE_RIGHT = 770.8
TABLE_TOP = 184.9
HEADER_MID_Y = 199.5
HEADER_BOT_Y = 214.2
ROW_HEIGHT = 12.3
BODY_BOT_Y = HEADER_BOT_Y + ROWS_PER_PAGE * ROW_HEIGHT  # ~374.1


def _load_fonts(page: pymupdf.Page) -> Tuple[str, str, pymupdf.Font, pymupdf.Font]:
    """Register Calibri regular/bold if available, else fall back to built-in Helvetica."""
    if os.path.exists(CALIBRI_REG_PATH) and os.path.exists(CALIBRI_BOLD_PATH):
        page.insert_font(fontname="calibri", fontfile=CALIBRI_REG_PATH)
        page.insert_font(fontname="calibrib", fontfile=CALIBRI_BOLD_PATH)
        return (
            "calibri",
            "calibrib",
            pymupdf.Font(fontfile=CALIBRI_REG_PATH),
            pymupdf.Font(fontfile=CALIBRI_BOLD_PATH),
        )
    return ("helv", "hebo", pymupdf.Font("helv"), pymupdf.Font("hebo"))


def _draw_text_aligned(
    page: pymupdf.Page,
    x0: float,
    x1: float,
    y_baseline: float,
    text: str,
    fontname: str,
    font_obj: pymupdf.Font,
    fontsize: float,
    color: Tuple[float, float, float] = COLOR_BLACK,
    align: str = "left",
    pad: float = 2.5,
) -> None:
    if not text:
        return
    # Shrink fontsize slightly if text overflows cell width
    avail = max(4.0, (x1 - x0) - 2 * pad)
    fs = fontsize
    tw = font_obj.text_length(text, fontsize=fs)
    while tw > avail and fs > 5.5:
        fs -= 0.3
        tw = font_obj.text_length(text, fontsize=fs)

    if align == "center":
        x = x0 + ((x1 - x0) - tw) / 2.0
    elif align == "right":
        x = x1 - pad - tw
    else:
        x = x0 + pad
    page.insert_text(pymupdf.Point(x, y_baseline), text, fontname=fontname, fontsize=fs, color=color)


def _draw_header_block(
    page: pymupdf.Page,
    invoice: Dict[str, Any],
    settings: Dict[str, Any],
    f_reg: str,
    f_bold: str,
    fo_reg: pymupdf.Font,
    fo_bold: pymupdf.Font,
    page_num: int,
    total_pages: int,
) -> None:
    # Title: GST INVOICE
    _draw_text_aligned(
        page, 0, PAGE_W, 74.5, "GST INVOICE", f_bold, fo_bold, 12.5, COLOR_BLACK, align="center"
    )
    if total_pages > 1:
        _draw_text_aligned(
            page,
            650,
            TABLE_RIGHT,
            74.5,
            f"Page {page_num} of {total_pages}",
            f_reg,
            fo_reg,
            8.0,
            COLOR_BLACK,
            align="right",
        )

    # Left: Seller Info
    page.insert_text(
        pymupdf.Point(21.4, 100.5),
        settings.get("company_name", "M/S Liveon Pharmaceutical"),
        fontname=f_bold,
        fontsize=15.6,
        color=COLOR_NAVY,
    )
    seller_lines = [
        settings.get("company_subtitle", ""),
        settings.get("address_line1", ""),
        settings.get("address_line2", ""),
        f"Phone: {settings.get('phone', '')}" if settings.get("phone") else "",
        f"DL No: {settings.get('dl_no', '')}" if settings.get("dl_no") else "",
        f"GSTIN: {settings.get('gstin', '')}" if settings.get("gstin") else "",
    ]
    y = 114.2
    for line in seller_lines:
        if line:
            page.insert_text(pymupdf.Point(20.2, y), line, fontname=f_bold, fontsize=8.7, color=COLOR_BLACK)
            y += 11.4

    # Middle: INVOICE # and DATE boxes
    inv_box = pymupdf.Rect(298.1, 86.2, 341.5, 105.5)
    page.draw_rect(inv_box, color=None, fill=COLOR_HEADER_BOX)
    _draw_text_aligned(page, 298.1, 341.5, 99.0, "INVOICE #", f_bold, fo_bold, 8.7, COLOR_WHITE, align="center")
    _draw_text_aligned(
        page, 298.1, 341.5, 114.5, str(invoice.get("invoice_number", "")), f_bold, fo_bold, 8.7, COLOR_BLACK, align="right", pad=3.0
    )

    date_box = pymupdf.Rect(365.3, 86.2, 456.6, 105.5)
    page.draw_rect(date_box, color=None, fill=COLOR_HEADER_BOX)
    _draw_text_aligned(page, 365.3, 456.6, 99.0, "DATE", f_bold, fo_bold, 8.7, COLOR_WHITE, align="left", pad=6.8)
    _draw_text_aligned(
        page, 365.3, 456.6, 114.5, str(invoice.get("invoice_date", "")), f_bold, fo_bold, 8.7, COLOR_BLACK, align="left", pad=8.5
    )

    # Right: BILL TO box & customer details
    bill_box = pymupdf.Rect(560.9, 86.2, 665.9, 105.5)
    page.draw_rect(bill_box, color=None, fill=COLOR_HEADER_BOX)
    _draw_text_aligned(page, 560.9, 665.9, 99.0, "BILL TO", f_bold, fo_bold, 8.7, COLOR_WHITE, align="center")

    cust_name = invoice.get("customer_name", "")
    page.insert_text(pymupdf.Point(562.4, 114.5), cust_name, fontname=f_bold, fontsize=9.4, color=COLOR_BLACK)
    cust_lines = [
        invoice.get("customer_address1", ""),
        invoice.get("customer_address2", ""),
        f"Phone: {invoice.get('customer_phone', '')}" if invoice.get("customer_phone") else "",
        f"DL No: {invoice.get('customer_dl_no', '')}" if invoice.get("customer_dl_no") else "",
        f"GSTIN: {invoice.get('customer_gstin', '')}" if invoice.get("customer_gstin") else "",
    ]
    cy = 126.0
    for line in cust_lines:
        if line:
            page.insert_text(pymupdf.Point(562.4, cy), line, fontname=f_bold, fontsize=7.8, color=COLOR_BLACK)
            cy += 11.3


def _draw_table_and_rows(
    page: pymupdf.Page,
    items: List[Dict[str, Any]],
    start_sno: int,
    f_reg: str,
    f_bold: str,
    fo_reg: pymupdf.Font,
    fo_bold: pymupdf.Font,
) -> None:
    # Header background
    header_rect = pymupdf.Rect(TABLE_LEFT, TABLE_TOP, TABLE_RIGHT, HEADER_BOT_Y)
    page.draw_rect(header_rect, color=None, fill=COLOR_TABLE_HEADER)

    # Header labels
    _draw_text_aligned(page, *COL_X["sno"], 202.8, "S.No", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["particular"], 202.8, "Particular", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["batch_no"], 202.8, "Batch No", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["hsn_code"], 202.8, "HSN Code", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, COL_X["qty"][0], COL_X["unit"][1], 202.8, "QTY", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["bonus"], 202.8, "Bonus", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["mrp"], 202.8, "MRP", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["rev_mrp"], 196.8, "Rev", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["rev_mrp"], 208.8, "MRP", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["expiry"], 202.8, "Expiry", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["rate"], 202.8, "Rate", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["total"], 202.8, "Total", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center")

    # SGST / CGST grouped header
    _draw_text_aligned(
        page, COL_X["sgst_rate"][0], COL_X["sgst_amt"][1], 195.8, "SGST", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center"
    )
    _draw_text_aligned(page, *COL_X["sgst_rate"], 210.2, "Rate%", f_bold, fo_bold, 9.0, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["sgst_amt"], 210.2, "Amount", f_bold, fo_bold, 9.0, COLOR_WHITE, align="center")

    _draw_text_aligned(
        page, COL_X["cgst_rate"][0], COL_X["cgst_amt"][1], 195.8, "CGST", f_bold, fo_bold, 9.4, COLOR_WHITE, align="center"
    )
    _draw_text_aligned(page, *COL_X["cgst_rate"], 210.2, "Rate%", f_bold, fo_bold, 9.0, COLOR_WHITE, align="center")
    _draw_text_aligned(page, *COL_X["cgst_amt"], 210.2, "Amount", f_bold, fo_bold, 9.0, COLOR_WHITE, align="center")

    _draw_text_aligned(page, *COL_X["total_amt"], 210.2, "Total Amount", f_bold, fo_bold, 9.2, COLOR_WHITE, align="center")

    # Grid horizontal lines (top, header mid for SGST/CGST, header bottom, and 13 rows)
    page.draw_line(pymupdf.Point(TABLE_LEFT, TABLE_TOP), pymupdf.Point(TABLE_RIGHT, TABLE_TOP), color=COLOR_BLACK, width=0.7)
    page.draw_line(
        pymupdf.Point(COL_X["sgst_rate"][0], HEADER_MID_Y),
        pymupdf.Point(COL_X["cgst_amt"][1], HEADER_MID_Y),
        color=COLOR_BLACK,
        width=0.7,
    )
    page.draw_line(pymupdf.Point(TABLE_LEFT, HEADER_BOT_Y), pymupdf.Point(TABLE_RIGHT, HEADER_BOT_Y), color=COLOR_BLACK, width=0.7)

    for r in range(1, ROWS_PER_PAGE + 1):
        ry = HEADER_BOT_Y + r * ROW_HEIGHT
        page.draw_line(pymupdf.Point(TABLE_LEFT, ry), pymupdf.Point(TABLE_RIGHT, ry), color=COLOR_BLACK, width=0.7)

    # Vertical grid lines
    full_vlines = [
        COL_X["sno"][0],
        COL_X["particular"][0],
        COL_X["batch_no"][0],
        COL_X["hsn_code"][0],
        COL_X["qty"][0],
        COL_X["bonus"][0],
        COL_X["mrp"][0],
        COL_X["rev_mrp"][0],
        COL_X["expiry"][0],
        COL_X["rate"][0],
        COL_X["total"][0],
        COL_X["sgst_rate"][0],
        COL_X["cgst_rate"][0],
        COL_X["total_amt"][0],
        COL_X["total_amt"][1],
    ]
    for vx in full_vlines:
        page.draw_line(pymupdf.Point(vx, TABLE_TOP), pymupdf.Point(vx, BODY_BOT_Y), color=COLOR_BLACK, width=0.7)

    # Unit divider (between qty and unit) starts below header
    page.draw_line(
        pymupdf.Point(COL_X["unit"][0], HEADER_BOT_Y),
        pymupdf.Point(COL_X["unit"][0], BODY_BOT_Y),
        color=COLOR_BLACK,
        width=0.7,
    )
    # SGST and CGST Rate%/Amount dividers start at HEADER_MID_Y
    for sub_vx in (COL_X["sgst_amt"][0], COL_X["cgst_amt"][0]):
        page.draw_line(
            pymupdf.Point(sub_vx, HEADER_MID_Y),
            pymupdf.Point(sub_vx, BODY_BOT_Y),
            color=COLOR_BLACK,
            width=0.7,
        )

    # Populate data rows
    for idx, it in enumerate(items):
        y_base = HEADER_BOT_Y + idx * ROW_HEIGHT + 9.4
        sno = start_sno + idx
        _draw_text_aligned(page, *COL_X["sno"], y_base, str(sno), f_reg, fo_reg, 8.7, align="right", pad=3.0)
        _draw_text_aligned(page, *COL_X["particular"], y_base, str(it.get("particular", "")), f_reg, fo_reg, 8.7, align="left")
        _draw_text_aligned(page, *COL_X["batch_no"], y_base, str(it.get("batch_no", "")), f_reg, fo_reg, 8.7, align="left")
        _draw_text_aligned(page, *COL_X["hsn_code"], y_base, str(it.get("hsn_code", "")), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["qty"], y_base, fmt_num(it.get("qty", 0)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["unit"], y_base, str(it.get("unit", "BOX")), f_reg, fo_reg, 8.5, align="center", pad=1.0)

        bonus_val = it.get("bonus")
        bonus_txt = "" if bonus_val is None or bonus_val == "" else fmt_num(bonus_val)
        _draw_text_aligned(page, *COL_X["bonus"], y_base, bonus_txt, f_reg, fo_reg, 8.7, align="right")

        mrp_val = it.get("mrp")
        _draw_text_aligned(page, *COL_X["mrp"], y_base, fmt_num(mrp_val) if mrp_val not in (None, "") else "", f_reg, fo_reg, 8.7, align="right")

        rev_mrp = it.get("rev_mrp")
        if rev_mrp not in (None, "", 0, 0.0):
            _draw_text_aligned(page, *COL_X["rev_mrp"], y_base, fmt_num(rev_mrp), f_reg, fo_reg, 8.7, align="right")

        _draw_text_aligned(page, *COL_X["expiry"], y_base, str(it.get("expiry_date", "")), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["rate"], y_base, fmt_rate(it.get("rate", 0)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["total"], y_base, fmt_num(it.get("line_total", 0)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["sgst_rate"], y_base, fmt_num(it.get("sgst_rate", 2.5)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["sgst_amt"], y_base, fmt_num(it.get("sgst_amount", 0)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["cgst_rate"], y_base, fmt_num(it.get("cgst_rate", 2.5)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["cgst_amt"], y_base, fmt_num(it.get("cgst_amount", 0)), f_reg, fo_reg, 8.7, align="right")
        _draw_text_aligned(page, *COL_X["total_amt"], y_base, fmt_num(it.get("total_amount", 0)), f_reg, fo_reg, 8.7, align="right")


def _draw_footer_summary(
    page: pymupdf.Page,
    invoice: Dict[str, Any],
    settings: Dict[str, Any],
    f_reg: str,
    f_bold: str,
    fo_reg: pymupdf.Font,
    fo_bold: pymupdf.Font,
) -> None:
    box_x0 = COL_X["cgst_rate"][0]  # 633.7
    box_mid = COL_X["total_amt"][0]  # 705.9
    box_x1 = TABLE_RIGHT             # 770.8
    row_h = 11.4

    summary_rows = [
        ("Total", fmt_money_summary(invoice.get("subtotal", 0))),
        ("Add CGST", fmt_money_summary(invoice.get("total_cgst", 0))),
        ("Add SGST", fmt_money_summary(invoice.get("total_sgst", 0))),
        ("Total Value", fmt_money_summary(invoice.get("total_value", 0))),
    ]

    top_y = BODY_BOT_Y
    bot_y = top_y + len(summary_rows) * row_h

    # Vertical borders of summary box
    for vx in (box_x0, box_mid, box_x1):
        page.draw_line(pymupdf.Point(vx, top_y), pymupdf.Point(vx, bot_y), color=COLOR_BLACK, width=0.7)

    for idx, (label, val) in enumerate(summary_rows):
        y1 = top_y + (idx + 1) * row_h
        page.draw_line(pymupdf.Point(box_x0, y1), pymupdf.Point(box_x1, y1), color=COLOR_BLACK, width=0.7)
        y_base = top_y + idx * row_h + 8.8
        _draw_text_aligned(page, box_x0, box_mid, y_base, label, f_bold, fo_bold, 8.7, align="center")
        _draw_text_aligned(page, box_mid, box_x1, y_base, val, f_bold, fo_bold, 8.7, align="right")

    # Words & Authorized Signatory
    words_y = top_y + row_h + 8.8
    page.insert_text(pymupdf.Point(20.2, words_y), "Words:", fontname=f_reg, fontsize=8.7, color=COLOR_BLACK)
    page.insert_text(
        pymupdf.Point(62.3, words_y),
        str(invoice.get("amount_in_words", "")),
        fontname=f_bold,
        fontsize=8.7,
        color=COLOR_BLACK,
    )

    sign_for = settings.get("signatory_for") or f"For {settings.get('company_name', '')}"
    sign_lbl = settings.get("signatory_label") or "Authorized Signatory"
    page.insert_text(pymupdf.Point(20.2, bot_y + 9.0), sign_for, fontname=f_reg, fontsize=8.7, color=COLOR_BLACK)
    page.insert_text(pymupdf.Point(20.2, bot_y + 42.8), sign_lbl, fontname=f_reg, fontsize=8.7, color=COLOR_BLACK)


def generate_invoice_pdf_bytes(invoice: Dict[str, Any], settings: Dict[str, Any]) -> bytes:
    """Generate a vector PDF matching the sample invoice and return raw PDF bytes."""
    # Ensure totals are present if called on unsaved draft
    items = invoice.get("items") or []
    if items and ("subtotal" not in invoice or "amount_in_words" not in invoice):
        calc = calculate_invoice(items)
        merged = dict(invoice)
        merged.update(calc)
        invoice = merged
        items = merged["items"]

    doc = pymupdf.open()
    chunks = [items[i : i + ROWS_PER_PAGE] for i in range(0, max(1, len(items)), ROWS_PER_PAGE)]
    total_pages = len(chunks)

    for page_idx, chunk in enumerate(chunks):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        f_reg, f_bold, fo_reg, fo_bold = _load_fonts(page)
        _draw_header_block(page, invoice, settings, f_reg, f_bold, fo_reg, fo_bold, page_idx + 1, total_pages)
        _draw_table_and_rows(page, chunk, page_idx * ROWS_PER_PAGE + 1, f_reg, f_bold, fo_reg, fo_bold)

        if page_idx == total_pages - 1:
            _draw_footer_summary(page, invoice, settings, f_reg, f_bold, fo_reg, fo_bold)
        else:
            _draw_text_aligned(
                page,
                TABLE_LEFT,
                TABLE_RIGHT,
                BODY_BOT_Y + 14.0,
                "Continued on next page...",
                f_bold,
                fo_bold,
                8.5,
                align="right",
            )

    pdf_bytes = doc.tobytes(deflate=True)
    doc.close()
    return pdf_bytes


def save_invoice_pdf(invoice: Dict[str, Any], settings: Dict[str, Any], out_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    data = generate_invoice_pdf_bytes(invoice, settings)
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path
