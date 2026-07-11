# Database Schema (private-finance-ledger)

All tables created with IF NOT EXISTS and foreign keys enabled.

## schema_migrations
- id (PK)
- migration (UNIQUE)
- applied_at

Tracks applied schema versions. Initial: 'initial_v1_transactions_import_batches'

## import_batches
- id (PK AUTOINCREMENT)
- file_name, file_path
- file_hash (UNIQUE) — SHA256 of source file for duplicate file detection
- import_time
- rows_total, inserted, updated, skipped, error
- date_start, date_end
- income_cents, expense_cents (totals)
- notes

## import_errors
- id (PK)
- batch_id (FK -> import_batches)
- source_row
- error_msg
- raw_data (JSON/text of bad row)
- created_at

Rows that could not be reliably imported or matched.

## transactions
Core table.

Columns:
- id (PK AUTOINCREMENT)
- transaction_key (TEXT, UNIQUE, indexed) — stable identifier (serial preferred, else composite)
- content_hash (TEXT, NOT NULL) — for change detection
- transaction_date (TEXT, indexed) — YYYY-MM-DD
- transaction_time (TEXT)
- account_name (TEXT)
- account_type (TEXT, default 'personal')
- type (TEXT) — 'income' | 'expense' | 'transfer'
- category1 (TEXT, indexed), category2 (TEXT)
- payee (TEXT, indexed)
- description (TEXT)
- amount (INTEGER, NOT NULL, cents) — RMB stored as fen (no floats)
- currency (TEXT, default 'CNY')
- original_serial (TEXT) — source流水号 / order id if present
- source_batch_id (FK -> import_batches)
- source_sheet (TEXT)
- source_row (INTEGER)
- created_at, updated_at (TEXT)

Constraints:
- UNIQUE(transaction_key)
- Foreign keys on batch_id
- amount always integer cents

Indexes on: transaction_key, transaction_date, payee, category1

**Money handling**: Always convert to cents on import. Never store float.

**No PII in schema design** beyond what user uploads (payee names etc. are user data).

Future migrations added via init_db.py or dedicated migration script (idempotent).
