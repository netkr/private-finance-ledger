# Deduplication Rules (private-finance-ledger)

## Core Principles
- Never rely on whole-row hash alone for identity.
- Two independent identifiers: transaction_key (identity) + content_hash (version).
- All matching uses parametrized SQL (no string concatenation of user data).
- File-level SHA-256 prevents accidental reprocessing of identical uploads.
- Real duplicate legitimate transactions on the same day are allowed (require differentiator).

## transaction_key (UNIQUE)
Purpose: Identify "the same real-world transaction".

**Priority order:**
1. If source provides reliable unique ID (流水号, 订单号, transaction_id, serial, order_id, original_serial) → key = account + serial + currency
2. Otherwise: stable composite of:
   - account_name
   - transaction_date
   - transaction_time (if present)
   - amount (cents)
   - currency
   - payee (normalized)
   - short description prefix (to help differentiate)
   - Hashed to fixed length for storage.

**Important**: "date + amount + payee" **alone** is NOT treated as unique. Same-day same-amount same-merchant coffee purchases are common and must be kept separate unless a serial distinguishes them.

## content_hash
Purpose: Detect if the *content* of a previously seen transaction has changed (e.g. user corrected category or description in source file).

Computed over **all standardized fields** (sorted, lowercased, nulls as empty, excluding audit fields like id/created/updated/batch).

If key exists but hash differs → UPDATE the row (set new values + updated_at).

If key exists and hash same → SKIP (no change).

## Import Decision Matrix
- transaction_key absent → INSERT (new)
- transaction_key present + content_hash same → SKIP
- transaction_key present + content_hash different → UPDATE
- Cannot determine reliable identity (e.g. missing critical fields and no serial) → log to import_errors, do not INSERT/UPDATE automatically. User can review rejected/ or manual fix.

## File-Level Dedup
Before processing rows:
- Compute SHA-256 of the uploaded file.
- If exact file_hash exists in import_batches:
  - Default: SKIP entire file (report "duplicate file").
  - With --force: re-process (useful for corrected mapping or re-standardization).

## Handling Ambiguity and Errors
- Rows with missing date or amount or unparseable → error row.
- Partial matches or high risk of collision → error, not silent overwrite.
- After import: verify no duplicate keys remain (SELECT COUNT(*) vs COUNT(DISTINCT transaction_key)).

## Example
Source row 1: 2026-06-01, 星巴克, 35.50, TXN001, 餐饮
→ key = "支付宝|TXN001|CNY" (if serial) or composite
→ hash = sha of full normalized

Re-upload same → skip

Re-upload with corrected category "饮品" → hash changes → UPDATE

Another real purchase same day same amount no serial → different key (time or row diff or desc) → separate INSERT

## Code Location
Logic in `scripts/import_transactions.py` + `common.py:compute_transaction_key`, `compute_content_hash`.

All decisions logged in import_batches + import_errors.
