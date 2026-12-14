# Liveon Pharmaceutical — GST Invoice & Billing App

A Windows desktop and local web application for pharmaceutical distribution GST billing, batch management, and sample-accurate PDF invoice generation.

## Features
- **Sample-Accurate GST Invoice PDF**: Generates vector PDFs in landscape US Letter matching the exact layout, typography, colors, grid, GST columns, Indian Rupee words, and signatory footer of `sample invoice.pdf` (including multi-page continuation if more than 13 items are added).
- **Customers / Distributors**: Add, edit, search, and delete billing parties with Address, Phone, DL No, and GSTIN.
- **Medicines & Batches**: Add medicines with HSN Code, Unit, and default SGST/CGST%; manage multiple batches per medicine, each with its own **Batch No**, **MRP**, **Rev MRP**, and **Expiry Date**.
- **Per-Invoice & Per-Customer Pricing**: Customize **Rate**, **QTY**, **Bonus**, and GST% on every invoice line (with optional suggestion of the customer's last rate for that medicine).
- **Automatic Calculations**: Live and server-verified calculation of Line Total, SGST Amount, CGST Amount, Total Amount, Taxable Total, Add CGST, Add SGST, rounded Total Value, and Indian Rupees in Words (`Rupees ... Only`).

## How to Run on Windows
1. **Desktop App Mode (this laptop):** Double-click `Launch_Windows_App.bat` or `Launch_Windows_App.pyw`.
2. **First-time Setup on Another Windows Laptop:**
   - Copy the `LiveonPharmaBilling` folder to the new laptop (install Python 3 from python.org with "Add python.exe to PATH" checked if not installed).
   - Double-click `Setup_And_Run.bat` — it automatically installs `pymupdf` if needed and launches the desktop window.
3. **Web Browser Mode:** Run `python app.py` and open `http://127.0.0.1:8765`.
4. **Run Tests:** `python -m unittest discover -s tests -v`
