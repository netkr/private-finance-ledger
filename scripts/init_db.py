#!/usr/bin/env python3
"""
Initialize or migrate the private finance ledger SQLite DB.
Idempotent. Enforces schema, foreign keys, permissions.
"""

import sys
import os
import sqlite3
from pathlib import Path

# Ensure we can import common
sys.path.insert(0, str(Path(__file__).parent))
from common import (
    get_data_dir, get_db_path, db_connect, set_file_permissions,
    compute_transaction_key, compute_content_hash,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    id INTEGER PRIMARY KEY,
    migration TEXT UNIQUE NOT NULL,
    applied_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT,
    file_path TEXT,
    file_hash TEXT UNIQUE,
    import_time TEXT DEFAULT (datetime('now')),
    rows_total INTEGER DEFAULT 0,
    rows_inserted INTEGER DEFAULT 0,
    rows_updated INTEGER DEFAULT 0,
    rows_skipped INTEGER DEFAULT 0,
    rows_error INTEGER DEFAULT 0,
    date_start TEXT,
    date_end TEXT,
    income_cents INTEGER DEFAULT 0,
    expense_cents INTEGER DEFAULT 0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS import_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER,
    source_row INTEGER,
    error_msg TEXT,
    raw_data TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (batch_id) REFERENCES import_batches(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_key TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    transaction_date TEXT,
    transaction_time TEXT,
    account_name TEXT,
    account_type TEXT DEFAULT 'personal',
    type TEXT DEFAULT 'expense',  -- income, expense, transfer
    category1 TEXT,
    category2 TEXT,
    payee TEXT,
    description TEXT,
    amount INTEGER NOT NULL DEFAULT 0,  -- in cents
    currency TEXT DEFAULT 'CNY',
    original_serial TEXT,
    source_batch_id INTEGER,
    source_sheet TEXT,
    source_row INTEGER,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    UNIQUE(transaction_key)
);

CREATE INDEX IF NOT EXISTS idx_tx_key ON transactions(transaction_key);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(transaction_date);
CREATE INDEX IF NOT EXISTS idx_tx_payee ON transactions(payee);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category1);
"""

ROW_FIELDS = ("transaction_date", "transaction_time", "account_name", "payee", "amount", "currency",
              "category1", "category2", "description", "original_serial", "type", "account_type")


def count_negative_amounts(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM transactions WHERE amount < 0").fetchone()[0]


def migrate_negative_amounts(conn) -> dict:
    """
    v1.2 及更早版本会把带符号导出（如支付宝 "-20.00"）原样存成负数，导致支出合计偏小、报告崩溃。
    本迁移把金额取绝对值（负数且无明确类型时视为支出），并按新值重算 transaction_key / content_hash。
    若重算后的 key 已被另一条记录占用（同一笔已用新版本重新导入过），保留原记录不动并计入 conflicts。
    """
    stats = {"fixed": 0, "conflicts": 0}
    rows = conn.execute(
        f"SELECT id, {', '.join(ROW_FIELDS)} FROM transactions WHERE amount < 0"
    ).fetchall()
    for r in rows:
        row = {k: r[k] for k in ROW_FIELDS}
        row["amount"] = -row["amount"]
        if row["type"] not in ("income", "expense", "transfer"):
            row["type"] = "expense"
        key = compute_transaction_key(row)
        clash = conn.execute(
            "SELECT id FROM transactions WHERE transaction_key = ? AND id != ?", (key, r["id"])
        ).fetchone()
        if clash:
            stats["conflicts"] += 1
            continue
        conn.execute(
            """UPDATE transactions SET amount = ?, type = ?, transaction_key = ?, content_hash = ?,
                   updated_at = datetime('now') WHERE id = ?""",
            (row["amount"], row["type"], key, compute_content_hash(row), r["id"]),
        )
        stats["fixed"] += 1
    return stats


def init_db(data_dir: str = None, verbose: bool = True, migrate_negative: bool = False) -> str:
    data_dir = get_data_dir(data_dir)
    db_path = get_db_path(data_dir)

    conn = db_connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.execute("""
            INSERT OR IGNORE INTO schema_migrations (migration)
            VALUES ('initial_v1_transactions_import_batches')
        """)
        conn.commit()
        set_file_permissions(db_path, 0o600)

        negatives = count_negative_amounts(conn)
        if negatives and migrate_negative:
            from backup_db import backup_db
            backup_path = backup_db(data_dir, verbose=False)
            print(f"迁移前已备份: {backup_path}")
            conn.execute("BEGIN IMMEDIATE")
            try:
                stats = migrate_negative_amounts(conn)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (migration) VALUES ('v2_abs_negative_amounts')"
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            print(f"负数金额迁移完成：修正 {stats['fixed']} 条，key 冲突未处理 {stats['conflicts']} 条。")
        elif negatives:
            print(
                f"[警告] 发现 {negatives} 条负数金额记录（旧版本导入带符号金额所致），会导致支出合计偏小、报告无法生成。\n"
                f"       确认后运行: python3 scripts/init_db.py --migrate-negative-amounts（会先自动备份）",
                file=sys.stderr,
            )

        if verbose:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            print(f"数据库已就绪: {db_path}")
            print(f"数据表: {', '.join(tables)}")
        return db_path
    finally:
        conn.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="初始化/迁移私人账本数据库（幂等）")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 ~/.private-finance-ledger/finance 或 PRIVATE_FINANCE_DATA_DIR）")
    parser.add_argument("--migrate-negative-amounts", action="store_true",
                        help="把旧版本存成负数的金额改为绝对值并重算去重键（先自动备份）")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    init_db(args.data_dir, verbose=not args.quiet, migrate_negative=args.migrate_negative_amounts)
    print("初始化完成（目录 0700，数据库 0600）。")
