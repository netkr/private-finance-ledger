#!/usr/bin/env python3
"""
Common utilities for private-finance-ledger Skill.
All paths expand ~ , enforce permissions, use parametrized queries.
"""

import os
import sys
import json
import hashlib
import sqlite3
import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List

DEFAULT_DATA_DIR = "~/.private-finance-ledger/finance"
LEGACY_DATA_DIR = "~/.hermes-private/finance"

def expand_path(p: str) -> str:
    """Expand ~ and return absolute path."""
    if not p:
        p = DEFAULT_DATA_DIR
    return os.path.abspath(os.path.expanduser(p))

def get_default_data_dir() -> str:
    """Return the generic default, preserving data from older installations."""
    if os.environ.get("PRIVATE_FINANCE_DATA_DIR"):
        return os.environ["PRIVATE_FINANCE_DATA_DIR"]
    if os.path.exists(expand_path(LEGACY_DATA_DIR)) and not os.path.exists(expand_path(DEFAULT_DATA_DIR)):
        return LEGACY_DATA_DIR
    return DEFAULT_DATA_DIR

def get_data_dir(config: Optional[Dict] = None) -> str:
    """Get or create data directory with 0700 perms. Returns expanded path."""
    if config is None:
        config = {}
    pf = config.get("private_finance", {})
    d = pf.get("data_dir") or get_default_data_dir()
    d = expand_path(d)
    os.makedirs(d, mode=0o700, exist_ok=True)
    for sub in ["imports", "backups", "rejected", "reports", "mappings"]:
        subp = os.path.join(d, sub)
        os.makedirs(subp, mode=0o700, exist_ok=True)
    # Ensure top level 0700
    try:
        os.chmod(d, 0o700)
        os.chmod(os.path.dirname(d) or d, 0o700)
    except Exception:
        pass
    return d

def get_db_path(data_dir: Optional[str] = None) -> str:
    if not data_dir:
        data_dir = get_data_dir()
    return os.path.join(data_dir, "ledger.db")

def db_connect(db_path: Optional[str] = None, readonly: bool = False, timeout: int = 30) -> sqlite3.Connection:
    """Connect with foreign keys, busy timeout, WAL. Returns connection."""
    if not db_path:
        db_path = get_db_path()
    uri = False
    if readonly:
        # Use URI for read-only if supported
        db_path = f"file:{db_path}?mode=ro"
        uri = True
    conn = sqlite3.connect(db_path, timeout=timeout, uri=uri)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn

def compute_file_hash(filepath: str) -> str:
    """SHA-256 of entire file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

def compute_content_hash(row: Dict[str, Any]) -> str:
    """SHA-256 of normalized stable fields for change detection."""
    exclude = {"id", "created_at", "updated_at", "source_batch_id", "source_row"}
    norm: Dict[str, str] = {}
    for k, v in sorted(row.items()):
        if k in exclude:
            continue
        if v is None:
            norm[k] = ""
        else:
            norm[k] = str(v).strip().lower()
    s = json.dumps(norm, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def compute_transaction_key(row: Dict[str, Any]) -> str:
    """
    Stable unique key.
    Priority: original_serial + account.
    Fallback: composite hash of key stable fields (never just date+amount+payee alone for uniqueness).
    """
    account = (row.get("account_name") or row.get("account") or "").strip()
    serial = (row.get("original_serial") or row.get("serial") or row.get("order_id") or row.get("流水号") or "").strip()
    currency = (row.get("currency") or "CNY").strip().upper()
    if serial:
        return f"{account}|{serial}|{currency}"
    # Fallback composite (include time and more to handle multiples)
    date = (row.get("transaction_date") or "").strip()
    time = (row.get("transaction_time") or "").strip()
    amount = str(row.get("amount") or 0)
    payee = (row.get("payee") or "").strip().lower()
    ref = (row.get("description") or "").strip().lower()[:20]
    raw = f"{account}|{date}|{time}|{amount}|{currency}|{payee}|{ref}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def to_cents(amount: Any, currency: str = "CNY") -> int:
    """Convert amount string/float to integer cents. CNY *100."""
    if amount is None or amount == "":
        return 0
    try:
        s = str(amount).strip().replace(",", "").replace("¥", "").replace("￥", "").replace(" ", "")
        val = float(s)
        if currency.upper() in ("CNY", "RMB", "CNH"):
            return int(round(val * 100))
        return int(round(val))
    except Exception:
        return 0

def parse_date(d: Any) -> Optional[str]:
    """Normalize to YYYY-MM-DD."""
    if not d:
        return None
    s = str(d).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%Y年%m月%d日"):
        try:
            return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except Exception:
            continue
    # Try loose
    try:
        if len(s) >= 8:
            # crude
            parts = [c for c in s if c.isdigit()]
            if len(parts) >= 8:
                return f"{parts[0:4]}-{parts[4:6]}-{parts[6:8]}"
    except Exception:
        pass
    return s[:10] if len(s) >= 10 else s

def normalize_row(raw: Dict[str, Any], mapping: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Apply mapping and standardize fields."""
    if mapping is None:
        mapping = {}
    row: Dict[str, Any] = {}
    # Apply mapping or direct
    for src, dst in mapping.items():
        if src in raw:
            row[dst] = raw[src]
    # Direct common fields if not mapped
    for k in ["transaction_date", "transaction_time", "account_name", "payee", "amount", "currency",
              "category1", "category2", "description", "original_serial", "type"]:
        if k not in row and k in raw:
            row[k] = raw[k]
    # Standardize
    # Handle datetime strings like "2024-01-15 12:30" — split date and time
    raw_dt = row.get("transaction_date") or row.get("date") or raw.get("日期") or raw.get("交易日期") or ""
    if raw_dt and " " in str(raw_dt).strip():
        parts = str(raw_dt).strip().split(" ", 1)
        row["transaction_date"] = parse_date(parts[0])
        row["transaction_time"] = parts[1].strip()[:8] if len(parts) > 1 else ""
    else:
        row["transaction_date"] = parse_date(raw_dt)
        row["transaction_time"] = str(row.get("transaction_time") or row.get("time") or "")[:8]
    # Also handle combined datetime field (日期 column may contain "YYYY-MM-DD HH:MM")
    if not row.get("transaction_date"):
        combined = str(raw.get("日期") or raw.get("交易日期") or "")
        row["transaction_date"] = parse_date(combined)
    row["account_name"] = str(row.get("account_name") or raw.get("账户") or row.get("account") or "Unknown").strip()
    row["payee"] = str(row.get("payee") or row.get("merchant") or row.get("收付款方") or "").strip()
    amt_raw = row.get("amount") or raw.get("金额") or 0
    curr = str(row.get("currency") or row.get("币种") or "CNY").strip().upper()
    row["amount"] = to_cents(amt_raw, curr)
    row["currency"] = curr
    row["category1"] = str(row.get("category1") or raw.get("一级分类") or raw.get("category") or raw.get("分类") or "未分类").strip()
    row["category2"] = str(row.get("category2") or raw.get("二级分类") or "").strip()
    row["description"] = str(row.get("description") or raw.get("备注") or row.get("desc") or "").strip()
    row["original_serial"] = str(row.get("original_serial") or row.get("serial") or row.get("流水号") or row.get("order_id") or "").strip()
    # Infer type from explicit column or heuristics
    raw_type = row.get("type") or raw.get("交易类型") or raw.get("收支") or raw.get("type") or raw.get("方向") or raw.get("类型") or ""
    t = str(raw_type).strip()
    if not row.get("type"):
        if "收入" in t or "income" in t.lower() or "in" == t.lower():
            row["type"] = "income"
        elif "转" in t or "transfer" in t.lower():
            row["type"] = "transfer"
        elif "支出" in t or "expense" in t.lower():
            row["type"] = "expense"
        else:
            row["type"] = "expense"
    row["account_type"] = str(row.get("account_type") or "personal").strip()
    return row

def get_skill_dir() -> str:
    """Best effort to find skill dir from __file__ or env."""
    # When executed, __file__ is in scripts/
    p = Path(__file__).parent.parent
    return str(p)

def load_config() -> Dict:
    """Stub for future config load. Currently returns defaults."""
    return {"private_finance": {"data_dir": DEFAULT_DATA_DIR}}

def set_file_permissions(path: str, mode: int = 0o600):
    """Set perms, best effort."""
    try:
        os.chmod(expand_path(path), mode)
    except Exception:
        pass

def set_dir_permissions(path: str, mode: int = 0o700):
    try:
        os.chmod(expand_path(path), mode)
    except Exception:
        pass
