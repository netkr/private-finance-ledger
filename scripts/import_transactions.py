#!/usr/bin/env python3
"""
Import transactions from CSV/XLSX with deduplication.
Always dry-run first. Real import: backup → single DB transaction → post-import checks.

Row-level problems (missing/invalid date or amount) never abort the import: they are
reported, logged to import_errors and written to rejected/. Any unexpected database
error rolls back the whole file.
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
    normalize_row, validate_row, type_was_defaulted, has_serial,
    detect_header_row, set_file_permissions,
)

DEFAULT_MAPPING = {
    "date": "transaction_date",
    "time": "transaction_time",
    "account": "account_name",
    "payee": "payee",
    "amount": "amount",
    "currency": "currency",
    "category": "category1",
    "type": "type",
    "description": "description",
    "serial": "original_serial",
}


def _rows_to_dicts(matrix, header_idx):
    headers = [str(c).strip() if c is not None else "" for c in matrix[header_idx]] if matrix else []
    rows = []
    for offset, values in enumerate(matrix[header_idx + 1:]):
        if all(v is None or str(v).strip() == "" for v in values):
            continue
        d = {headers[j]: values[j] for j in range(min(len(headers), len(values))) if headers[j]}
        # 1-based line/row number in the source file, for error reports
        rows.append((header_idx + 2 + offset, d))
    return headers, rows


def read_csv_rows(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        matrix = list(csv.reader(f))
    return _rows_to_dicts(matrix, detect_header_row(matrix))


def read_xlsx_rows(path, sheet_name=None):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ImportError("读取 XLSX 需要 openpyxl：python3 -m pip install openpyxl")
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name is None:
            sheet_name = wb.sheetnames[0]
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"工作表不存在: {sheet_name}（可选: {', '.join(wb.sheetnames)}）")
        matrix = [list(r) for r in wb[sheet_name].iter_rows(values_only=True)]
    finally:
        wb.close()
    return _rows_to_dicts(matrix, detect_header_row(matrix))


def load_mapping(mapping_arg: str = None, data_dir: str = None):
    """Mapping from: a JSON file path, a name saved under <data_dir>/mappings/, or an inline JSON string."""
    if not mapping_arg:
        return dict(DEFAULT_MAPPING)
    if os.path.isfile(expand_path(mapping_arg)):
        with open(expand_path(mapping_arg), encoding="utf-8") as f:
            return json.load(f)
    if data_dir:
        named = os.path.join(data_dir, "mappings", f"{mapping_arg}.json")
        if os.path.isfile(named):
            with open(named, encoding="utf-8") as f:
                return json.load(f)
    try:
        mapping = json.loads(mapping_arg)
    except json.JSONDecodeError:
        raise ValueError(f"--mapping 既不是文件、也不是已保存的映射名，也不是合法 JSON: {mapping_arg}")
    if not isinstance(mapping, dict):
        raise ValueError("--mapping 必须是 {\"源列名\": \"内部字段\"} 形式的 JSON 对象")
    return mapping


def prepare_rows(raw_rows, mapping):
    """Normalize + validate. Returns (valid, rejected, stats). valid items carry key/hash."""
    valid, rejected = [], []
    defaulted = 0
    seen = {}
    in_file_dupes = 0
    for line_no, raw in raw_rows:
        row = normalize_row(raw, mapping)
        errors = validate_row(row)
        if errors:
            rejected.append({"source_row": line_no, "errors": errors, "raw": raw})
            continue
        if type_was_defaulted(raw, mapping):
            defaulted += 1
        key = compute_transaction_key(row)
        n = seen.get(key, 0) + 1
        seen[key] = n
        if n > 1:
            if has_serial(row):
                # Same serial twice in one file = the same transaction listed twice
                in_file_dupes += 1
            else:
                # No serial: identical-looking rows are separate genuine transactions
                # (e.g. two coffees at the same time). Keep them apart, stable across re-imports.
                key = f"{key}#{n}"
        valid.append({"row": row, "key": key, "hash": compute_content_hash(row), "source_row": line_no})
    return valid, rejected, {"type_defaulted": defaulted, "in_file_duplicate_serials": in_file_dupes}


def classify(conn, valid):
    """Count new / update / skip against the DB (without writing)."""
    counts = {"new": 0, "update": 0, "skip": 0}
    for item in valid:
        existing = conn.execute(
            "SELECT content_hash FROM transactions WHERE transaction_key = ?", (item["key"],)
        ).fetchone()
        if not existing:
            counts["new"] += 1
        elif existing[0] == item["hash"]:
            counts["skip"] += 1
        else:
            counts["update"] += 1
    return counts


def totals(valid):
    inc = sum(i["row"]["amount"] for i in valid if i["row"]["type"] == "income")
    exp = sum(i["row"]["amount"] for i in valid if i["row"]["type"] == "expense")
    dates = [i["row"]["transaction_date"] for i in valid]
    return inc, exp, (min(dates) if dates else None), (max(dates) if dates else None)


def write_rejected(data_dir, file_name, rejected):
    if not rejected:
        return None
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = os.path.join(data_dir, "rejected", f"{ts}_{Path(file_name).stem}.jsonl")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in rejected:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    set_file_permissions(path, 0o600)
    return path


def perform_import(conn, valid, rejected, batch_info, force=False):
    """Real import inside one transaction. Returns stats incl. batch_id."""
    stats = {"total": len(valid) + len(rejected), "inserted": 0, "updated": 0, "skipped": 0,
             "error": len(rejected)}
    file_hash = batch_info["file_hash"]
    inc, exp, dmin, dmax = totals(valid)

    conn.execute("BEGIN IMMEDIATE")
    try:
        # A forced re-import keeps the original batch's file_hash (UNIQUE) and records the hash in notes
        stored_hash = None if force else file_hash
        notes = f"forced re-import of {file_hash}" if force else "import via script"
        cur = conn.execute(
            """INSERT INTO import_batches (file_name, file_path, file_hash, rows_total, date_start, date_end,
                   income_cents, expense_cents, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (batch_info["file_name"], batch_info["file_path"], stored_hash, stats["total"],
             dmin, dmax, inc, exp, notes),
        )
        batch_id = cur.lastrowid

        for r in rejected:
            conn.execute(
                "INSERT INTO import_errors (batch_id, source_row, error_msg, raw_data) VALUES (?, ?, ?, ?)",
                (batch_id, r["source_row"], "; ".join(r["errors"]),
                 json.dumps(r["raw"], ensure_ascii=False, default=str)[:2000]),
            )

        for item in valid:
            r, key, chash = item["row"], item["key"], item["hash"]
            existing = conn.execute(
                "SELECT content_hash FROM transactions WHERE transaction_key = ?", (key,)
            ).fetchone()
            if not existing:
                conn.execute(
                    """INSERT INTO transactions
                       (transaction_key, content_hash, transaction_date, transaction_time, account_name,
                        account_type, type, category1, category2, payee, description, amount, currency,
                        original_serial, source_batch_id, source_sheet, source_row)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (key, chash, r["transaction_date"], r["transaction_time"], r["account_name"],
                     r["account_type"], r["type"], r["category1"], r["category2"], r["payee"],
                     r["description"], r["amount"], r["currency"], r["original_serial"],
                     batch_id, batch_info["sheet"], item["source_row"]),
                )
                stats["inserted"] += 1
            elif existing[0] == chash:
                stats["skipped"] += 1
            else:
                conn.execute(
                    """UPDATE transactions SET
                           content_hash = ?, transaction_date = ?, transaction_time = ?, account_name = ?,
                           type = ?, category1 = ?, category2 = ?, payee = ?, description = ?, amount = ?,
                           currency = ?, original_serial = ?, updated_at = datetime('now'),
                           source_batch_id = ?, source_row = ?
                       WHERE transaction_key = ?""",
                    (chash, r["transaction_date"], r["transaction_time"], r["account_name"], r["type"],
                     r["category1"], r["category2"], r["payee"], r["description"], r["amount"],
                     r["currency"], r["original_serial"], batch_id, item["source_row"], key),
                )
                stats["updated"] += 1

        conn.execute(
            """UPDATE import_batches SET rows_inserted = ?, rows_updated = ?, rows_skipped = ?, rows_error = ?
               WHERE id = ?""",
            (stats["inserted"], stats["updated"], stats["skipped"], stats["error"], batch_id),
        )

        # Post-import checks run inside the transaction so a failure rolls everything back
        dupes = conn.execute(
            "SELECT COUNT(*) - COUNT(DISTINCT transaction_key) FROM transactions"
        ).fetchone()[0]
        accounted = stats["inserted"] + stats["updated"] + stats["skipped"] + stats["error"]
        if dupes:
            raise RuntimeError(f"导入后发现 {dupes} 个重复 transaction_key")
        if accounted != stats["total"]:
            raise RuntimeError(f"行数核对失败：处理 {accounted} 行，文件共 {stats['total']} 行")
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    stats["integrity_check"] = integrity
    stats["batch_id"] = batch_id
    stats["db_total"] = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    if integrity != "ok":
        print(f"[警告] integrity_check 结果异常: {integrity}，请用导入前备份恢复。", file=sys.stderr)
    return stats


def print_preview(valid, rejected, extra, counts, already_imported):
    inc, exp, dmin, dmax = totals(valid)
    print(f"有效行: {len(valid)}，问题行: {len(rejected)}")
    print(f"预计 新增 {counts['new']} / 更新 {counts['update']} / 跳过 {counts['skip']}")
    print(f"收入合计: {inc / 100:.2f}，支出合计: {exp / 100:.2f}（转账不计入）")
    if dmin:
        print(f"日期范围: {dmin} 至 {dmax}")
    if extra["type_defaulted"]:
        print(f"[注意] {extra['type_defaulted']} 行没有可识别的收支类型列，已按金额符号或默认“支出”处理；"
              "如含收入，请用 --mapping 指定类型列。")
    if extra["in_file_duplicate_serials"]:
        print(f"[注意] 文件内有 {extra['in_file_duplicate_serials']} 行流水号重复，将视为同一笔（后者覆盖前者）。")
    for r in rejected[:10]:
        print(f"  问题行 {r['source_row']}: {'; '.join(r['errors'])}")
    if len(rejected) > 10:
        print(f"  ……其余 {len(rejected) - 10} 行见导入后的 rejected/ 文件")
    if already_imported:
        print("[注意] 该文件已导入过（文件哈希相同）；正式导入会跳过，除非加 --force。")


def main():
    parser = argparse.ArgumentParser(description="导入账单（CSV/XLSX），务必先 --dry-run")
    parser.add_argument("--file", "-f", required=True)
    parser.add_argument("--dry-run", action="store_true", help="只预览，不写数据库")
    parser.add_argument("--force", action="store_true", help="文件已导入过也重新处理（用于修正映射后重导）")
    parser.add_argument("--mapping", default=None,
                        help="列映射：JSON 文件路径、mappings/ 下已保存的名称，或内联 JSON")
    parser.add_argument("--sheet", default=None, help="XLSX 工作表名（默认第一个）")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    path = expand_path(args.file)
    if not os.path.isfile(path):
        sys.exit(f"文件不存在: {path}")

    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        sys.exit("不支持旧版 .xls（openpyxl 无法读取）。请在 Excel/WPS/Numbers 中另存为 .xlsx 或 .csv 后再导入。")
    if ext not in (".csv", ".xlsx"):
        sys.exit(f"不支持的文件类型: {ext}（支持 .csv / .xlsx）")

    data_dir = get_data_dir(args.data_dir)
    dbp = get_db_path(data_dir)
    if not os.path.exists(dbp):
        from init_db import init_db
        init_db(data_dir, verbose=False)

    try:
        if ext == ".csv":
            _, raw_rows = read_csv_rows(path)
            sheet = "csv"
        else:
            _, raw_rows = read_xlsx_rows(path, args.sheet)
            sheet = args.sheet or "sheet1"
        mapping = load_mapping(args.mapping, data_dir)
    except (OSError, ValueError, ImportError, UnicodeDecodeError) as e:
        sys.exit(f"读取失败: {e}")

    file_hash = compute_file_hash(path)
    valid, rejected, extra = prepare_rows(raw_rows, mapping)
    print(f"文件: {os.path.basename(path)}（哈希 {file_hash[:12]}…），原始行 {len(raw_rows)}")
    print(f"列映射: {json.dumps(mapping, ensure_ascii=False)}")

    conn = db_connect(dbp)
    try:
        already = conn.execute("SELECT id FROM import_batches WHERE file_hash = ?", (file_hash,)).fetchone()
        counts = classify(conn, valid)
        if args.dry_run:
            print("\n=== 预演（dry-run）===")
            print_preview(valid, rejected, extra, counts, bool(already))
            print("未写入任何数据。")
            return
        if already and not args.force:
            print("该文件已导入过（文件哈希相同），已跳过。确需重导请加 --force。")
            return
        if not valid and not rejected:
            print("文件中没有数据行，未导入。")
            return

        from backup_db import backup_db
        backup_path = backup_db(data_dir, verbose=False)
        batch_info = {"file_name": os.path.basename(path), "file_path": path,
                      "file_hash": file_hash, "sheet": sheet}
        try:
            stats = perform_import(conn, valid, rejected, batch_info, force=args.force)
        except Exception as e:
            sys.exit(f"导入失败，已整体回滚，数据库未改动: {e}\n导入前备份: {backup_path}")
        rejected_path = write_rejected(data_dir, path, rejected)

        print("\n=== 导入报告 ===")
        print_preview(valid, rejected, extra, counts, False)
        print(json.dumps(stats, indent=2, ensure_ascii=False))
        print(f"导入前备份: {backup_path}")
        if rejected_path:
            print(f"问题行明细: {rejected_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
