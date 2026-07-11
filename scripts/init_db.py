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
from common import get_data_dir, get_db_path, db_connect, set_file_permissions, set_dir_permissions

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

def init_db(data_dir: str = None, verbose: bool = True) -> str:
    data_dir = data_dir or get_data_dir()
    db_path = get_db_path(data_dir)
    set_dir_permissions(data_dir, 0o700)

    conn = db_connect(db_path)
    try:
        # Create schema
        conn.executescript(SCHEMA)

        # Record migration
        conn.execute("""
            INSERT OR IGNORE INTO schema_migrations (migration)
            VALUES ('initial_v1_transactions_import_batches')
        """)

        conn.commit()

        # Set DB permissions
        set_file_permissions(db_path, 0o600)

        if verbose:
            print(f"DB initialized at: {db_path}")
            print("Tables: schema_migrations, import_batches, import_errors, transactions")
            # Quick check
            cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in cur.fetchall()]
            print("Existing tables:", tables)
        return db_path
    finally:
        conn.close()

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Initialize private finance ledger DB")
    parser.add_argument("--data-dir", default=None, help="Override data dir (default ~/.private-finance-ledger/finance or PRIVATE_FINANCE_DATA_DIR)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    init_db(args.data_dir, verbose=not args.quiet)
    print("DB init complete. Permissions set (dir 0700, db 0600).")
