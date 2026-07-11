#!/usr/bin/env python3
"""
Inspect uploaded ledger file (CSV / XLSX / XLS).
Detect sheets, header, suggest mapping, show desensitized preview.
"""

import sys
import os
import csv
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, expand_path, normalize_row

def detect_header_row(rows, keywords=None):
    if keywords is None:
        keywords = ["日期", "date", "时间", "amount", "金额", "收付款方", "商户", "payee", "流水号", "serial", "分类", "category"]
    for i, row in enumerate(rows[:10]):  # scan first 10
        row_str = " ".join([str(x).lower() for x in row if x]).lower()
        matches = sum(1 for k in keywords if k.lower() in row_str)
        if matches >= 2:
            return i
    return 0  # fallback first row

def suggest_mapping(headers):
    """Map common Chinese/English headers to internal fields."""
    mapping = {}
    header_lower = {h.lower().strip(): h for h in headers if h}
    aliases = {
        "transaction_date": ["日期", "date", "交易日期", "交易时间", "时间"],
        "transaction_time": ["时间", "time", "时分"],
        "account_name": ["账户", "account", "卡号", "银行"],
        "payee": ["收付款方", "商户", "商家", "payee", "merchant", "对方"],
        "amount": ["金额", "amount", "交易金额"],
        "currency": ["币种", "currency", "币别"],
        "category1": ["分类", "category", "一级分类", "类型"],
        "category2": ["二级分类", "subcategory"],
        "description": ["描述", "备注", "desc", "说明", "交易说明"],
        "original_serial": ["流水号", "serial", "订单号", "交易号", "id", "交易id"],
    }
    for internal, candidates in aliases.items():
        for cand in candidates:
            for hl, orig in header_lower.items():
                if cand.lower() in hl or hl in cand.lower():
                    mapping[orig] = internal
                    break
            if internal in mapping:
                break
    return mapping

def read_csv_preview(path, max_rows=5):
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    return rows

def read_xlsx_preview(path, max_rows=5):
    try:
        from openpyxl import load_workbook
    except ImportError:
        print("openpyxl not available. Install with: /path/to/venv/bin/pip install openpyxl")
        sys.exit(1)
    wb = load_workbook(path, data_only=True, read_only=True)
    sheets = wb.sheetnames
    all_data = {}
    for sheet in sheets[:3]:  # limit
        ws = wb[sheet]
        data = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i > 20: break
            data.append(list(row))
        all_data[sheet] = data
    wb.close()
    return sheets, all_data

def main():
    parser = argparse.ArgumentParser(description="Inspect ledger file and suggest mapping")
    parser.add_argument("--file", "-f", required=True, help="Path to CSV or XLSX")
    parser.add_argument("--max-preview", type=int, default=5)
    args = parser.parse_args()

    path = expand_path(args.file)
    if not os.path.exists(path):
        print(f"File not found: {path}")
        sys.exit(1)

    ext = os.path.splitext(path)[1].lower()
    print(f"File: {path}")
    print(f"Type: {ext}")

    if ext in (".csv", ".txt"):
        rows = read_csv_preview(path)
        header_idx = detect_header_row(rows)
        headers = rows[header_idx] if rows else []
        data_rows = rows[header_idx+1:header_idx+1+args.max_preview]
        print(f"\nDetected header row index: {header_idx}")
        print("Headers:", headers)
        mapping = suggest_mapping(headers)
        print("\nSuggested mapping (source -> internal):")
        print(json.dumps(mapping, ensure_ascii=False, indent=2))

        print("\nPreview (first data rows, raw):")
        for i, r in enumerate(data_rows):
            print(f"  Row {header_idx+1+i}: {r}")

        # Normalized preview
        print("\nNormalized preview (using suggested mapping):")
        for i, r in enumerate(data_rows):
            raw = dict(zip(headers, r))
            norm = normalize_row(raw, mapping)
            # Desensitize amount a bit for display
            disp = norm.copy()
            if disp.get("amount"):
                disp["amount"] = f"{disp['amount']/100:.2f} (cents: {disp['amount']})"
            print(f"  {disp}")

    elif ext in (".xlsx", ".xls"):
        try:
            sheets, all_data = read_xlsx_preview(path)
            print(f"\nSheets: {sheets}")
            for sheet, data in all_data.items():
                print(f"\n=== Sheet: {sheet} ===")
                header_idx = detect_header_row(data)
                headers = data[header_idx] if data else []
                print("Headers:", headers)
                mapping = suggest_mapping(headers)
                print("Suggested mapping:")
                print(json.dumps(mapping, ensure_ascii=False, indent=2))
                print("Preview rows:")
                for i, r in enumerate(data[header_idx+1:header_idx+1+args.max_preview]):
                    print(f"  {r}")
        except Exception as e:
            print(f"Error reading xlsx: {e}")
            sys.exit(1)
    else:
        print("Unsupported extension. Supported: .csv .xlsx .xls")
        sys.exit(1)

    print("\nNext steps:")
    print("1. Review mapping. For recurring format, note it.")
    print("2. Dry-run import: python scripts/import_transactions.py --file ... --dry-run")
    print("3. Real import after review.")

if __name__ == "__main__":
    main()
