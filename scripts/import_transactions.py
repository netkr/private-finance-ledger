#!/usr/bin/env python3
"""
Import transactions from CSV/XLSX/XLS with deduplication.
Always dry-run first recommended. Single transaction for real import.
"""

import sys
import os
import csv
import json
import argparse
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import (
    get_data_dir, get_db_path, db_connect, expand_path,
    compute_file_hash, compute_transaction_key, compute_content_hash,
    normalize_row, to_cents, set_file_permissions
)
try:
    from openpyxl import load_workbook
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

def read_csv_rows(path):
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        for r in reader:
            rows.append(dict(r))
    return headers, rows

def read_xlsx_rows(path, sheet_name=None):
    if not HAS_OPENPYXL:
        raise ImportError("openpyxl required for XLSX. pip install openpyxl")
    wb = load_workbook(path, data_only=True, read_only=True)
    if sheet_name is None:
        sheet_name = wb.sheetnames[0]
    ws = wb[sheet_name]
    rows = []
    headers = None
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            headers = [str(c).strip() if c else "" for c in row]
            continue
        if all(c is None for c in row):
            continue
        d = {headers[j]: row[j] for j in range(min(len(headers), len(row)))}
        rows.append(d)
    wb.close()
    return headers, rows

def load_mapping(mapping_arg: str = None, data_dir: str = None):
    """Load mapping from arg (json str or file path) or default."""
    if mapping_arg:
        if os.path.exists(expand_path(mapping_arg)):
            with open(expand_path(mapping_arg)) as f:
                return json.load(f)
        else:
            return json.loads(mapping_arg)
    # Default simple mapping for test CSV
    return {
        "date": "transaction_date",
        "time": "transaction_time",
        "account": "account_name",
        "payee": "payee",
        "amount": "amount",
        "currency": "currency",
        "category": "category1",
        "type": "type",
        "description": "description",
        "serial": "original_serial"
    }

def dry_run_import(conn, normalized_rows: list, batch_info: dict) -> dict:
    """Simulate without writing. Return counts."""
    stats = {"total": len(normalized_rows), "new": 0, "update": 0, "skip": 0, "error": 0}
    for r in normalized_rows:
        try:
            key = compute_transaction_key(r)
            chash = compute_content_hash(r)
            cur = conn.execute("SELECT content_hash FROM transactions WHERE transaction_key = ?", (key,))
            existing = cur.fetchone()
            if not existing:
                stats["new"] += 1
            elif existing[0] == chash:
                stats["skip"] += 1
            else:
                stats["update"] += 1
        except Exception:
            stats["error"] += 1
    return stats

def perform_import(conn, normalized_rows: list, batch_info: dict, force: bool = False) -> dict:
    """Real import inside transaction. Returns stats + batch_id."""
    stats = {"total": len(normalized_rows), "inserted": 0, "updated": 0, "skipped": 0, "error": 0}
    batch_id = None

    # File level dedup
    file_hash = batch_info.get("file_hash")
    if file_hash and not force:
        cur = conn.execute("SELECT id FROM import_batches WHERE file_hash = ?", (file_hash,))
        if cur.fetchone():
            print("File hash already imported. Use --force to reprocess.")
            return stats

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Create batch record
        cur = conn.execute("""
            INSERT INTO import_batches (file_name, file_path, file_hash, rows_total, notes)
            VALUES (?, ?, ?, ?, ?)
        """, (batch_info.get("file_name"), batch_info.get("file_path"), file_hash, stats["total"], "import via script"))
        batch_id = cur.lastrowid

        income_c = 0
        expense_c = 0
        min_date = None
        max_date = None

        for idx, r in enumerate(normalized_rows):
            try:
                key = compute_transaction_key(r)
                chash = compute_content_hash(r)
                date = r.get("transaction_date")
                amt = r.get("amount", 0)
                ttype = r.get("type", "expense")
                if ttype == "income":
                    income_c += amt
                elif ttype == "expense":
                    expense_c += amt

                if date:
                    min_date = min(min_date, date) if min_date else date
                    max_date = max(max_date, date) if max_date else date

                cur = conn.execute("SELECT id, content_hash FROM transactions WHERE transaction_key = ?", (key,))
                existing = cur.fetchone()

                source_row = idx + 2  # approx

                if not existing:
                    conn.execute("""
                        INSERT INTO transactions 
                        (transaction_key, content_hash, transaction_date, transaction_time, account_name,
                         account_type, type, category1, category2, payee, description, amount, currency,
                         original_serial, source_batch_id, source_sheet, source_row)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (key, chash, date, r.get("transaction_time"), r.get("account_name"),
                          r.get("account_type"), ttype, r.get("category1"), r.get("category2"),
                          r.get("payee"), r.get("description"), amt, r.get("currency"),
                          r.get("original_serial"), batch_id, batch_info.get("sheet"), source_row))
                    stats["inserted"] += 1
                elif existing[1] == chash:
                    stats["skipped"] += 1
                else:
                    # UPDATE
                    conn.execute("""
                        UPDATE transactions SET
                            content_hash = ?, transaction_date = ?, transaction_time = ?,
                            account_name = ?, type = ?, category1 = ?, category2 = ?, payee = ?,
                            description = ?, amount = ?, currency = ?, original_serial = ?,
                            updated_at = datetime('now'), source_batch_id = ?
                        WHERE transaction_key = ?
                    """, (chash, date, r.get("transaction_time"), r.get("account_name"),
                          ttype, r.get("category1"), r.get("category2"), r.get("payee"),
                          r.get("description"), amt, r.get("currency"), r.get("original_serial"),
                          batch_id, key))
                    stats["updated"] += 1
            except Exception as e:
                stats["error"] += 1
                conn.execute("""
                    INSERT INTO import_errors (batch_id, source_row, error_msg, raw_data)
                    VALUES (?, ?, ?, ?)
                """, (batch_id, idx, str(e), json.dumps(r, ensure_ascii=False)[:2000]))

        # Update batch totals
        conn.execute("""
            UPDATE import_batches SET
                rows_inserted = ?, rows_updated = ?, rows_skipped = ?, rows_error = ?,
                date_start = ?, date_end = ?, income_cents = ?, expense_cents = ?
            WHERE id = ?
        """, (stats["inserted"], stats["updated"], stats["skipped"], stats["error"],
              min_date, max_date, income_c, expense_c, batch_id))

        conn.commit()

        # Post checks
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        print(f"Integrity check: {integrity}")

        total_tx = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        print(f"Total transactions in DB after import: {total_tx}")

    except Exception as e:
        conn.rollback()
        print(f"Import failed, rolled back: {e}")
        raise
    finally:
        conn.close()

    stats["batch_id"] = batch_id
    return stats

def main():
    parser = argparse.ArgumentParser(description="Import ledger transactions (dry-run recommended first)")
    parser.add_argument("--file", "-f", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="Force reprocess even if file hash seen")
    parser.add_argument("--mapping", default=None, help="JSON mapping or path to json file")
    parser.add_argument("--sheet", default=None)
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    path = expand_path(args.file)
    if not os.path.isfile(path):
        print("File not found")
        sys.exit(1)

    data_dir = get_data_dir() if not args.data_dir else expand_path(args.data_dir)
    dbp = get_db_path(data_dir)
    if not os.path.exists(dbp):
        print("DB not initialized. Running init...")
        # inline init
        from init_db import init_db
        init_db(data_dir)

    file_hash = compute_file_hash(path)
    print(f"File hash: {file_hash[:16]}...")

    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".csv":
            headers, raw_rows = read_csv_rows(path)
            sheet = "csv"
        elif ext in (".xlsx", ".xls"):
            headers, raw_rows = read_xlsx_rows(path, args.sheet)
            sheet = args.sheet or "sheet1"
        else:
            print("Unsupported file type")
            sys.exit(1)
    except Exception as e:
        print(f"Read error: {e}")
        sys.exit(1)

    mapping = load_mapping(args.mapping, data_dir)
    print(f"Using mapping: {mapping}")

    normalized = []
    for r in raw_rows:
        try:
            norm = normalize_row(r, mapping)
            if norm.get("transaction_date") and norm.get("amount") is not None:
                normalized.append(norm)
        except Exception as e:
            print(f"Normalize error on row: {e}")

    print(f"Parsed {len(raw_rows)} raw rows -> {len(normalized)} valid normalized")

    conn = db_connect(dbp)
    try:
        if args.dry_run:
            stats = dry_run_import(conn, normalized, {"file_hash": file_hash})
            print("\n=== DRY RUN REPORT ===")
            print(f"Total parsed: {len(normalized)}")
            print(f"Estimated new: {stats['new']}, update: {stats['update']}, skip: {stats['skip']}, error: {stats['error']}")
            # Simple totals
            inc = sum(r["amount"] for r in normalized if r.get("type") == "income")
            exp = sum(r["amount"] for r in normalized if r.get("type") == "expense")
            print(f"Est. income: {inc/100:.2f} CNY, expense: {exp/100:.2f} CNY")
            dates = [r["transaction_date"] for r in normalized if r.get("transaction_date")]
            if dates:
                print(f"Date range: {min(dates)} to {max(dates)}")
            print("No changes made (dry-run).")
        else:
            # Backup first
            from backup_db import backup_db
            backup_path = backup_db(data_dir, verbose=True)
            print(f"Backup before import: {backup_path}")

            batch_info = {
                "file_name": os.path.basename(path),
                "file_path": path,
                "file_hash": file_hash,
                "sheet": sheet
            }
            stats = perform_import(conn, normalized, batch_info, force=args.force)
            print("\n=== IMPORT REPORT ===")
            print(json.dumps(stats, indent=2, ensure_ascii=False))
            print(f"Backup: {backup_path}")
            print("Import complete. Verify with query or integrity checks.")
    finally:
        conn.close()

if __name__ == "__main__":
    main()
